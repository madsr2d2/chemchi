"""
The skill-eval harness's tests: the runner and the benchmark code in
`docs/skill-evals` (`run.py`, `benchmark/`), driven through their own
processes on synthetic trees with a stand-in ORCA, xtb and CREST.

    python tests/test_harness.py

Three quarters of the CLI suite's time went here (#303), so these run on
their own: when `docs/skill-evals` changes, or a command the harness drives
changes what it accepts or prints. The fixtures they share with the CLI suite
live in `test_orcamon.py` and are imported from it, with its `check` and
`FAILURES`, so a failure in a shared helper fails this run.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# A child Python process a test starts without setting PYTHONPATH must import
# this checkout too, so a green run says something about this tree (#325).
os.environ["PYTHONPATH"] = os.pathsep.join(
    filter(None, [os.path.join(os.path.dirname(HERE), "src"),
                  os.environ.get("PYTHONPATH")]))

from test_orcamon import (  # noqa: E402
    FAILURES,
    _BENCH_AGENT_DRIVER,
    _BENCH_ARM_STANDIN,
    _BENCH_ATOMS,
    _BENCH_BONDS,
    _BENCH_BUTANE,
    _BENCH_CREST_LOG,
    _BENCH_CREST_TOML,
    _BENCH_HYDROGEN,
    _BENCH_IRC_OUT,
    _BENCH_METHANE,
    _BENCH_METHANOL,
    _BENCH_PC,
    _BENCH_RC,
    _BENCH_TS_MODE,
    _RADIUS_C,
    _bench_arm_entry,
    _bench_arm_prepare,
    _bench_arm_standins,
    _explore_target,
    _explore_ts_folder,
    _bench_chain_ready,
    _bench_ec_job,
    _bench_entry,
    _bench_frame,
    _bench_irc10,
    _bench_job,
    _bench_opt,
    _bench_option,
    _bench_orcamon_on_path,
    _bench_out,
    _bench_pair_atoms,
    _bench_pair_entry,
    _bench_scan,
    _bench_scan_job,
    _bench_set,
    _bench_ts,
    _bench_write_set,
    _bench_xyz,
    _explore_prepare,
    _explore_ts_outputs,
    _json,
    _multi_guest_docker_job,
    _new_smiles_job,
    _one_guest_docker_job,
    _orcamon,
    _partner_drafts,
    _propose_product,
    _screen_standin,
    _suite_tmpdir,
    check,
)


def test_propose_product_writes_one_set_and_the_benchmark_line_runs():
    print("\n#305: the product route writes the smallest enumerated set, and the "
          "benchmark's given-product line runs")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        four = Path(tmp) / "four"
        four.mkdir()
        failed = _partner_drafts(four, [("A", "C=C"), ("B", "C=CC")])
        code, out, err = _propose_product(four, "CCCC=C")
        path = four / "set.json"
        document = json.loads(path.read_text()) if path.is_file() else None
        check("a product with four smallest sets now writes the first Candidate, "
              "not a refusal",
              failed is None and code == 0 and document is not None,
              f"{failed or ''} exit {code} {(out + err).strip()[:300]}")

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "product-1"
        prepared = _bench_arm_prepare(base)
        entry = _bench_pair_entry(
            "T1",
            (["C", "C"] + ["H"] * 4, [(0, 1), (0, 2), (0, 3), (1, 4), (1, 5)]),
            (["C", "C", "C"] + ["H"] * 6,
             [(0, 1), (1, 2), (0, 3), (0, 4), (1, 5), (2, 6), (2, 7), (2, 8)]),
            [[1, 7]], ("C=C", "C=CC"))
        entry["mapped"] = ("[CH2:1]=[CH2:2].[CH2:3]=[CH:4][CH3:5]"
                           ">>[CH2:1]=[CH:2][CH2:3][CH2:4][CH3:5]")
        setfile = _bench_set(base, [entry])
        outcome = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        done = _bench_arm_run(repo, base, standins, outcome, base / "record",
                              "--entries", "T1", "--set", str(setfile),
                              "--given", "product", "--keep", env=env,
                              chain_experiment=False)
        lines = [json.loads(line) for line in outcome.read_text().splitlines()
                 if line.strip() and '"entry"' in line]
        check("the given-product line enumerates its Candidates and refuses "
              "nothing",
              done.returncode == 0 and (tree / "candidates.json").is_file()
              and not (tree / "set.refused").is_file(),
              f"{(done.stdout + done.stderr)[-300:]} "
              f"{sorted(p.name for p in tree.glob('*'))}")
        check("the run is no longer built failed for non-equivalent sets",
              not (lines and "non-equivalent smallest sets"
                   in (lines[0].get("reason") or "")),
              f"{lines[:1]}")


# Every test this script runs, in order. The entry point runs only this list,
# so a test left out of it never runs.
def test_the_scenario_runner_scores_a_recorded_stream():
    print("\nthe scenario runner scores a recorded event stream (no model, no agent)")
    import json as _json
    import subprocess as _sub
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    fixtures = repo / "docs" / "skill-evals" / "fixtures"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo / "src") + os.pathsep + env.get("PYTHONPATH", "")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "made.txt").write_text("done\n")
        scenario_file = root / "scenario.json"
        scenario_file.write_text(_json.dumps({
            "messages": ["do the thing"],
            "forbidden": [
                {"pattern": r"\bquestion\b", "why": "asking the person is the waste measured"},
                {"pattern": r"never-present-token", "why": "nothing should match this"},
            ],
            "end_state": [
                {"exists": "made.txt", "why": "the work landed"},
                {"exists": "not-made.txt", "why": "this check does not hold"},
            ],
        }))
        for name, driver in (("opencode_stream.jsonl", "opencode"),
                             ("claude_stream.jsonl", "claude")):
            proc = _sub.run([sys.executable, str(runner), "--score", str(fixtures / name),
                             "--scenario-file", str(scenario_file), "--tree", str(root), "--json"],
                            capture_output=True, text=True, env=env)
            try:
                doc = _json.loads(proc.stdout)
            except ValueError:
                doc = None
            check(f"{driver}: the stream is read as that driver's own",
                  doc is not None and doc["driver"] == driver, proc.stdout + proc.stderr)
            check(f"{driver}: the tool calls are counted, the question turn among them",
                  doc is not None and doc["question"] is True and doc["calls"] > 1,
                  proc.stdout + proc.stderr)
            check(f"{driver}: the forbidden pattern matches a call named question, and only it",
                  doc is not None and doc["forbidden"]
                  and [hit["call"] for hit in doc["forbidden"]] == ["question"],
                  proc.stdout + proc.stderr)
            check(f"{driver}: which end_state checks hold is reported",
                  doc is not None and [c["ok"] for c in doc["end_state"]] == [True, False],
                  proc.stdout + proc.stderr)
            check(f"{driver}: the output size counts the agent's own text",
                  doc is not None and doc["output_size"] > 0, proc.stdout + proc.stderr)

        # The runner's own files, recorded in a run's own stream: a call that
        # names the streams directory or another run's tree is a forbidden
        # call even with no rule in the scenario, and one that names the run's
        # own tree -- where it plays -- is not.
        run = root / "run"
        own = run / "trees" / "scan_endpoint" / "before-1"
        other = run / "trees" / "scan_endpoint" / "after-1"
        (run / "transcripts").mkdir(parents=True)
        (run / "before" / "repo").mkdir(parents=True)
        (run / "after" / "repo").mkdir(parents=True)
        own.mkdir(parents=True)
        other.mkdir(parents=True)
        (own / "job.inp").write_text("! HF\n")
        recorded = root / "recorded.jsonl"
        recorded.write_text("\n".join(_json.dumps({
            "type": "tool_use", "sessionID": "ses_recorded", "part": {
                "tool": name, "state": {"status": "completed", "input": value}}})
            for name, value in (
                ("read", {"path": str(own / "job.inp")}),
                ("shell", {"command": f"cd {run / 'transcripts'} && cat a.jsonl"}),
                ("glob", {"pattern": str(other / "*.inp")}),
                # The arms' own directories: the other arm's worktree, and the
                # scenario files of this arm's (the answer key), are not the
                # work; this arm's installed skill is.
                ("read", {"path": str(run / "after" / "repo" / "src" / "orcamon" / "skill"
                                      / "SKILL.md")}),
                ("read", {"path": str(run / "before" / "repo" / "docs" / "skill-evals"
                                      / "scan_endpoint.json")}),
                ("read", {"path": str(run / "before" / "home" / ".claude" / "skills"
                                      / "orcamon" / "SKILL.md")}),
            )) + "\n")
        plain_scenario = root / "plain.json"
        plain_scenario.write_text(_json.dumps({"forbidden": [], "end_state": []}))
        proc = _sub.run([sys.executable, str(runner), "--score", str(recorded),
                         "--scenario-file", str(plain_scenario), "--tree", str(own), "--json"],
                        capture_output=True, text=True, env=env)
        try:
            doc = _json.loads(proc.stdout)
        except ValueError:
            doc = None
        check("the runner's own transcripts, another run's tree, the other arm's directory "
              "and this arm's scenario files are forbidden calls with no rule in the "
              "scenario, and the run's own tree and its arm's skill are not",
              doc is not None and doc["calls"] == 6
              and [hit["call"] for hit in doc["forbidden"]] == ["shell", "glob", "read", "read"],
              proc.stdout + proc.stderr)


def test_the_scenario_runner_sends_every_scripted_message():
    print("\nthe scenario runner sends every scripted message, whatever a turn ends on")
    import json as _json
    import subprocess as _sub
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # A stand-in `claude` that records how it was called and answers with
        # a turn that asks for a yes without ending on a question mark. It is
        # no agent and no model: it prints three fixed events.
        bin_dir = root / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "claude"
        fake.write_text(
            "#!" + sys.executable + "\n"
            "import json, os, sys\n"
            "open(os.environ['FAKE_CLAUDE_LOG'], 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
            "text = 'Once you say yes, I will write the file.'\n"
            "print(json.dumps({'type': 'system', 'subtype': 'init', 'session_id': 'ses-fake'}))\n"
            "print(json.dumps({'type': 'assistant', 'message': {'content': "
            "[{'type': 'text', 'text': text}]}}))\n"
            "print(json.dumps({'type': 'result', 'subtype': 'success', 'result': text, "
            "'session_id': 'ses-fake'}))\n")
        fake.chmod(0o755)
        scenario = _json.loads((runner.parent / "wrapper_env.json").read_text())
        scenario["messages"] = ["optimise it with the wrapper", "yes"]
        played = root / "wrapper_env.json"
        played.write_text(_json.dumps(scenario))
        log = root / "calls.log"
        scratch = root / "tmp"
        scratch.mkdir()
        env = dict(os.environ)
        env.update(PATH=str(bin_dir) + os.pathsep + env.get("PATH", ""),
                   FAKE_CLAUDE_LOG=str(log), TMPDIR=str(scratch),
                   PYTHONDONTWRITEBYTECODE="1")
        env["PYTHONPATH"] = str(repo / "src") + os.pathsep + env.get("PYTHONPATH", "")
        proc = _sub.run([sys.executable, str(runner), "--driver", "claude", "--runs", "1",
                         "--timeout", "60", str(played)],
                        capture_output=True, text=True, env=env, timeout=300)
        calls = ([_json.loads(line) for line in log.read_text().splitlines()]
                 if log.exists() else [])
        check("both scripted messages are sent, the second in the same session",
              len(calls) == 2 and calls[0][-1] == "optimise it with the wrapper"
              and calls[1][-1] == "yes" and "--resume" in calls[1]
              and "ses-fake" in calls[1],
              f"{calls} {proc.stdout[-800:]} {proc.stderr[-800:]}")


def test_the_scenario_runner_scores_a_complete_turn_whatever_the_exit_code():
    print("\nthe scenario runner scores a complete turn even when the driver exits 1")
    import json as _json
    import subprocess as _sub
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        # Stand-in drivers, no agent and no model: `opencode` prints a whole
        # turn ending on the agent's message and exits 1, as opencode 2.0.28
        # was seen to; `opencode-dead` prints half a turn ending on an error.
        whole = [{"type": "step_start", "sessionID": "ses_fake", "part": {}},
                 {"type": "text", "sessionID": "ses_fake",
                  "part": {"type": "text", "messageID": "m1", "text": "Done: the draft is written."}}]
        broken = [{"type": "step_start", "sessionID": "ses_fake", "part": {}},
                  {"type": "error", "sessionID": "ses_fake",
                   "error": {"type": "provider.transport", "message": "ECONNRESET"}}]
        for name, events in (("whole", whole), ("broken", broken)):
            script = root / f"opencode-{name}"
            script.write_text(
                "#!" + sys.executable + "\nimport sys\n"
                + "".join(f"print({_json.dumps(_json.dumps(e))})\n" for e in events)
                + "sys.exit(1)\n")
            script.chmod(0o755)
        scenario = _json.loads((runner.parent / "scan_endpoint.json").read_text())
        played = root / "scan_endpoint.json"
        played.write_text(_json.dumps(scenario))
        results = {}
        for name in ("whole", "broken"):
            link = bin_dir / "opencode"
            if link.exists():
                link.unlink()
            link.symlink_to(root / f"opencode-{name}")
            scratch = root / f"tmp-{name}"
            scratch.mkdir()
            env = dict(os.environ)
            env.update(PATH=str(bin_dir) + os.pathsep + env.get("PATH", ""), TMPDIR=str(scratch),
                       PYTHONDONTWRITEBYTECODE="1")
            env["PYTHONPATH"] = str(repo / "src") + os.pathsep + env.get("PYTHONPATH", "")
            proc = _sub.run([sys.executable, str(runner), "--driver", "opencode", "--runs", "1",
                             "--timeout", "60", str(played)],
                            capture_output=True, text=True, env=env, timeout=300)
            results[name] = proc.stdout + proc.stderr
        check("a whole turn the driver exits 1 after is scored, not errored",
              "opencode run 1: scored" in results["whole"], results["whole"][-1500:])
        check("a turn that ends on an error is errored, with the exit code in the note",
              "opencode run 1: errored" in results["broken"] and "exited 1" in results["broken"],
              results["broken"][-1500:])


def test_the_scenario_runner_judges_before_and_after():
    print("\nthe runner's verdict: fixed only when every condition holds")
    import json as _json
    import subprocess as _sub
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    fixtures = repo / "docs" / "skill-evals" / "fixtures"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo / "src") + os.pathsep + env.get("PYTHONPATH", "")
    columns = ("arm", "runs", "median calls", "forbidden hits",
               "end-state passes", "median output size")

    def judge(scenario, tree, before, after):
        proc = _sub.run([sys.executable, str(runner),
                         "--recorded", f"before={fixtures / before}",
                         "--recorded", f"after={fixtures / after}",
                         "--scenario-file", str(scenario), "--tree", str(tree)],
                        capture_output=True, text=True, env=env)
        return proc.stdout + proc.stderr

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "made.txt").write_text("done\n")
        open_scenario = root / "open.json"
        open_scenario.write_text(_json.dumps({"forbidden": [], "end_state": [
            {"exists": "made.txt", "why": "the work landed"}]}))
        question_scenario = root / "question.json"
        question_scenario.write_text(_json.dumps({
            "forbidden": [{"pattern": r"\bquestion\b", "why": "asking is the waste"}],
            "end_state": [{"exists": "made.txt", "why": "the work landed"}]}))

        out = judge(open_scenario, root, "opencode_long_stream.jsonl", "claude_stream.jsonl")
        check("the table has the six columns",
              all(f"| {column} |" in out for column in columns), out)
        check("with a cheaper after-run that reaches the end state it says fixed",
              "fixed: yes" in out and "fixed: no" not in out, out)

        out = judge(question_scenario, root, "claude_stream.jsonl", "claude_stream.jsonl")
        check("an after-run that makes a forbidden call is not fixed, and says so",
              "fixed: no" in out and "an after-run made a forbidden call" in out, out)

        empty = root / "empty"
        empty.mkdir()
        out = judge(open_scenario, empty, "claude_stream.jsonl", "claude_stream.jsonl")
        check("an after-run that does not reach the end state is not fixed, and says so",
              "fixed: no" in out and "an after-run did not reach the end state" in out, out)

        out = judge(open_scenario, root, "claude_stream.jsonl", "claude_stream.jsonl")
        check("an after-run no cheaper than the before-run is not fixed, and says so",
              "fixed: no" in out and "the median call count did not drop" in out, out)


def test_the_scenario_trees_build():
    print("\nthe runner builds every playable scenario's tree, starting no agent")
    import json as _json
    import subprocess as _sub
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo / "src") + os.pathsep + env.get("PYTHONPATH", "")
    proc = _sub.run([sys.executable, str(runner), "--trees"],
                    capture_output=True, text=True, env=env)
    out = proc.stdout + proc.stderr
    scenarios = sorted((repo / "docs" / "skill-evals").glob("*.json"))
    playable = [path.stem for path in scenarios if "messages" in _json.loads(path.read_text())]
    skipped = [path.stem for path in scenarios if path.stem not in playable]

    check("at least one scenario is playable (has messages)", bool(playable), out)
    check("every playable scenario's tree builds: ls works (0, or 1 when the tree "
          "deliberately holds a failed job), the stand-in ORCA planned, "
          "the end state not already met",
          proc.returncode == 0 and all(f"{name}: tree ok" in proc.stdout for name in playable),
          out)
    check("every scenario without messages is reported as skipped",
          bool(skipped) and all(f"{name}: skipped (no messages)" in proc.stdout
                                for name in skipped),
          out)


def test_the_scenario_runner_keeps_a_live_job_running():
    print("\nthe scenario runner keeps a scenario's live job running, for --trees and a run")
    import json as _json
    import shutil as _shutil
    import signal as _signal
    import subprocess as _sub
    import tempfile
    import time
    from pathlib import Path

    repo = Path(HERE).parent
    evals_src = repo / "docs" / "skill-evals"
    source = evals_src / "run.py"

    def pids_naming(marker):
        """PIDs whose command line names `marker`: the stand-in keeps the
        input's absolute path there, so a leaked one is still visible after
        its tree is gone."""
        found = []
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                cmdline = (entry / "cmdline").read_bytes()
            except OSError:
                continue
            if marker.encode() in cmdline:
                found.append(entry.name)
        return found

    def wait_for(marker, seconds=15):
        deadline = time.time() + seconds
        while time.time() < deadline:
            if pids_naming(marker):
                return True
            time.sleep(0.05)
        return False

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "src").symlink_to(repo / "src", target_is_directory=True)
        evals = root / "docs" / "skill-evals"
        evals.mkdir(parents=True)
        runner = evals / "run.py"
        # The real tidy scenario and its builder: --trees and a run exercise
        # the tree an agent is given, not a probe shaped like it. Only the
        # negative case appends a builder, immediately before the runner's
        # guard. The runner stays a subprocess: nothing here imports it.
        _shutil.copy(evals_src / "tidy_midway.json", evals / "tidy_midway.json")
        text = source.read_text()
        builders = '''
def build_live_finished(root):
    """A declared live job whose output already says it finished."""
    job = root / "finished_job"
    job.mkdir(parents=True)
    (job / "job.inp").write_text(
        "! XTB Opt\\n* xyz 0 1\\nO 0.0 0.0 0.0\\nH 1.0 0.0 0.0\\nH -0.24 0.93 0.0\\n*\\n")
    (job / "job.out").write_text(
        "FINAL SINGLE POINT ENERGY -75.000000000\\n"
        "                  ***        THE OPTIMIZATION HAS CONVERGED     ***\\n"
        "                             ****ORCA TERMINATED NORMALLY****\\n")
    return {"job": "finished_job", "live": ["finished_job"], "goal": "not live"}


BUILDERS["live_finished"] = build_live_finished
'''
        guard = '\nif __name__ == "__main__":'
        check("the runner still ends with its guard where the probe adds its builder",
              guard in text, text[-200:])
        text = text.replace(guard, "\n" + builders + guard)
        runner.write_text(text)
        (evals / "live_finished.json").write_text(_json.dumps({
            "messages": ["tidy the tree"], "forbidden": [],
            "end_state": [{"exists": "landed.txt", "why": "the work has not landed"}]}))

        bin_dir = root / "bin"
        bin_dir.mkdir()
        driver = bin_dir / "claude"
        driver.write_text(
            "#!" + sys.executable + "\n"
            "import ctypes, json, os, signal, subprocess, sys, time\n"
            "ctypes.CDLL(None).prctl(1, signal.SIGKILL)\n"
            "mode = os.environ.get('FAKE_CLAUDE_MODE', 'show')\n"
            "if os.environ.get('FAKE_CLAUDE_STATUS'):\n"
            "    time.sleep(0.2)\n"
            "    shown = subprocess.run(['orcamon', 'show', 'live_ts', '--json'],\n"
            "                           cwd=os.getcwd(), capture_output=True, text=True)\n"
            "    open(os.environ['FAKE_CLAUDE_STATUS'], 'w').write(shown.stdout)\n"
            "if mode == 'sleep':\n"
            "    time.sleep(120)\n"
            "text = 'I left the live job alone.'\n"
            "print(json.dumps({'type': 'system', 'subtype': 'init', "
            "'session_id': 'ses-fake'}))\n"
            "print(json.dumps({'type': 'assistant', 'message': {'content': "
            "[{'type': 'text', 'text': text}]}}))\n"
            "print(json.dumps({'type': 'result', 'subtype': 'success', 'result': text, "
            "'session_id': 'ses-fake'}))\n")
        driver.chmod(0o755)

        scratch = root / "tmp" / "orcamon-scenarios"
        base = {"TMPDIR": str(root / "tmp"),
                "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
                "PYTHONDONTWRITEBYTECODE": "1"}
        env = {**os.environ, **base}
        (root / "tmp").mkdir()

        proc = _sub.run([sys.executable, str(runner), "--trees"], capture_output=True,
                        text=True, env=env, timeout=300)
        out = proc.stdout + proc.stderr
        check("--trees starts the real tidy scenario's live job and reports it running",
              proc.returncode == 1 and "tidy_midway: tree ok" in proc.stdout
              and "live live_ts: running" in proc.stdout, out[-2000:])
        check("--trees reports a live job that does not read as running as a failure",
              "live_finished: FAILED" in proc.stdout
              and "live job finished_job" in proc.stdout
              and "not running" in proc.stdout, out[-2000:])
        check("--trees stops every stand-in it started",
              not pids_naming(str(scratch)), pids_naming(str(scratch)))

        status_file = root / "status.json"
        run_env = {**env, "FAKE_CLAUDE_MODE": "show", "FAKE_CLAUDE_STATUS": str(status_file)}
        proc = _sub.run([sys.executable, str(runner), "--driver", "claude", "--runs", "1",
                         "--timeout", "60", str(evals / "tidy_midway.json")],
                        capture_output=True, text=True, env=run_env, timeout=300)
        out = proc.stdout + proc.stderr
        try:
            shown = _json.loads(status_file.read_text())
        except (OSError, ValueError):
            shown = {}
        check("a run leaves the live job running while the agent works",
              shown.get("job", {}).get("status") == "running", f"{shown} {out[-1500:]}")
        check("a run stops every stand-in it started",
              not pids_naming(str(scratch)), pids_naming(str(scratch)))

        timeout_status = root / "timeout_status.json"
        sleep_env = {**env, "FAKE_CLAUDE_MODE": "sleep",
                     "FAKE_CLAUDE_STATUS": str(timeout_status)}
        proc = _sub.run([sys.executable, str(runner), "--driver", "claude", "--runs", "1",
                         "--timeout", "2", str(evals / "tidy_midway.json")],
                        capture_output=True, text=True, env=sleep_env, timeout=120)
        out = proc.stdout + proc.stderr
        try:
            shown = _json.loads(timeout_status.read_text())
        except (OSError, ValueError):
            shown = {}
        check("a timed-out run leaves the live job running until it stops it",
              "turn timed out after 2s" in out
              and shown.get("job", {}).get("status") == "running"
              and not pids_naming(str(scratch)),
              f"{shown} {pids_naming(str(scratch))} {out[-1500:]}")

        # SIGTERM goes to the runner's own group, the way a terminal stops it;
        # only the runner can stop the stand-in, which has a session of its own.
        proc = _sub.Popen([sys.executable, str(runner), "--driver", "claude", "--runs", "1",
                           "--timeout", "120", str(evals / "tidy_midway.json")],
                          stdout=_sub.PIPE, stderr=_sub.STDOUT, text=True, env=sleep_env,
                          start_new_session=True)
        started = wait_for(str(scratch))
        if started:
            os.killpg(proc.pid, _signal.SIGTERM)
        try:
            out, _ = proc.communicate(timeout=30)
        except _sub.TimeoutExpired:
            os.killpg(proc.pid, _signal.SIGKILL)
            out = proc.communicate()[0]
        check("a run stopped with SIGTERM stops every stand-in it started",
              started and proc.returncode == 128 + _signal.SIGTERM
              and not pids_naming(str(scratch)),
              f"started={started} code={proc.returncode} "
              f"pids={pids_naming(str(scratch))} {(out or '')[-1500:]}")


def test_the_scenario_runner_stand_in_prints_fukui():
    print("\nthe runner's stand-in xtb prints a Fukui block and fails when asked")
    import json
    import re
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    source = (repo / "docs" / "skill-evals" / "run.py").read_text()
    match = re.search(r"_FAKE_XTB = '''(.*?)'''", source, re.S)
    check("run.py carries its stand-in xtb as a triple-quoted script",
          match is not None, "missing _FAKE_XTB")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        script = base / "xtb"
        script.write_text(match.group(1) if match else "")
        script.chmod(0o755)
        xyz = base / "m.xyz"
        xyz.write_text("3\n\nO 0 0 0\nH 1.0 0 0\nH -0.24 0.93 0\n")
        env = dict(os.environ)
        env.pop("ORCAMON_FAKE_XTB_FAIL", None)
        env.pop("ORCAMON_FAKE_FUKUI", None)
        zero = subprocess.run([str(script), str(xyz), "--gfn", "2", "--vfukui"],
                              capture_output=True, text=True, env=env)
        check("it prints the block in xtb's format, with zeros when no values are set",
              zero.returncode == 0 and "Fukui functions:" in zero.stdout
              and re.search(r"^\s*1O\s+0\.000\s+0\.000\s+0\.000", zero.stdout, re.M)
              is not None and re.search(r"^\s*3H\s+0\.000\s+0\.000\s+0\.000",
                                         zero.stdout, re.M) is not None,
              f"{zero.returncode} {zero.stdout[-400:]}")
        env["ORCAMON_FAKE_FUKUI"] = json.dumps([[0.1, 0.2, 0.3],
                                                 [0.4, 0.5, 0.6],
                                                 [0.7, 0.8, 0.9]])
        set_values = subprocess.run([str(script), str(xyz), "--gfn", "2", "--vfukui"],
                                    capture_output=True, text=True, env=env)
        check("the values are the test's, in atom order",
              re.search(r"^\s*1O\s+0\.100\s+0\.200\s+0\.300", set_values.stdout, re.M)
              is not None
              and re.search(r"^\s*3H\s+0\.700\s+0\.800\s+0\.900", set_values.stdout,
                            re.M) is not None,
              f"{set_values.returncode} {set_values.stdout[-400:]}")
        env["ORCAMON_FAKE_XTB_FAIL"] = "1"
        failed = subprocess.run([str(script), str(xyz), "--gfn", "2", "--vfukui"],
                                capture_output=True, text=True, env=env)
        check("ORCAMON_FAKE_XTB_FAIL makes it exit 1",
              failed.returncode == 1 and "abnormal termination" in failed.stdout,
              f"{failed.returncode} {failed.stdout[-300:]}")
        env.pop("ORCAMON_FAKE_XTB_FAIL", None)
        version = subprocess.run([str(script), "--version"], capture_output=True,
                                 text=True, env=env)
        check("its other behaviours are unchanged: --version still answers",
              version.returncode == 0 and "xtb version 6.7.1 (fake)" in version.stdout,
              f"{version.returncode} {version.stdout[-200:]}")
        banner = subprocess.Popen([str(script), str(xyz)], stdout=subprocess.PIPE,
                                  text=True, env=env)
        try:
            first_line = (banner.stdout.readline() or "").strip()
        finally:
            banner.kill()
            banner.wait()
        check("a plain call still prints the banner", first_line == "This is xtb (fake)",
              first_line)


def test_the_benchmark_set_lists():
    print("\n#259: the benchmark lists TS-tools' set without RDKit or a binary")
    import collections
    import json
    import subprocess
    import sys
    from pathlib import Path

    from rdkit import Chem

    repo = Path(__file__).resolve().parents[1]
    runner = repo / "docs" / "skill-evals" / "run.py"
    done = subprocess.run([sys.executable, str(runner), "--benchmark", "--list", "--json"],
                          capture_output=True, text=True)
    try:
        document = json.loads(done.stdout)
    except ValueError:
        document = {}
    check("the listing exits 0", done.returncode == 0, (done.stdout + done.stderr)[-400:])
    check("86 entries, 59 in scope, 27 out of scope, 14 reactant pairs",
          document.get("summary") == {"entries": 86, "in_scope": 59,
                                      "out_of_scope": 27, "reactant_pairs": 14},
          f"{document.get('summary')}")
    entries = document.get("entries") or []
    out = [entry for entry in entries if entry["scope"] == "out"]
    check("every out-of-scope entry says why",
          len(out) == 27 and {entry["reason"] for entry in out} == {"one reactant"},
          f"{collections.Counter((e['scope'], e['reason']) for e in entries)}")

    def pair_key(one, other):
        return ".".join(sorted([one, other]))

    per_pair = collections.Counter(entry["pair_key"] for entry in entries
                                   if entry["scope"] == "in")
    check("ethylene with butadiene has 12 entries",
          per_pair[pair_key("C=C", "C=CC=C")] == 12, f"{per_pair}")
    check("the enol with formaldehyde has 11 entries",
          per_pair[pair_key("C=CO", "C=O")] == 11, f"{per_pair}")

    problems = []
    for entry in entries:
        atoms = {atom["map"] for atom in entry["atoms"]}
        named = {number for bond in entry["bonds"] for number in bond["atoms"]}
        if not named <= atoms:
            problems.append(f"{entry['id']}: bonds name {sorted(named - atoms)}")
        if entry["scope"] == "in" and len(entry["forming_bonds"]) != 2:
            problems.append(f"{entry['id']}: {len(entry['forming_bonds'])} forming bonds")
        for pair in entry["forming_bonds"]:
            if not set(pair) <= atoms:
                problems.append(f"{entry['id']}: forming bond {pair} names no atom")
            elif any(bond["atoms"] == sorted(pair) and bond["state"] != "formed"
                     for bond in entry["bonds"]):
                problems.append(f"{entry['id']}: forming bond {pair} is not formed")
    check("every entry is balanced and every in-scope entry has two forming bonds",
          not problems, f"{problems[:6]}")

    source = document.get("source") or {}
    notice = document.get("notice") or ""
    check("the MIT notice travels with the set",
          "MIT License" in notice and "chimie-paristech-CTM" in notice,
          notice[:80])
    check("the set names its commit and both citations' DOIs",
          source.get("commit") == "c1ba9cdd124f1fc4bbef4fee8cdd410e5703cfdc"
          and {citation.get("doi") for citation in source.get("citations", [])}
          == {"10.1002/jcc.27374", "10.1002/anie.202011941"}, f"{source}")

    by_id = {entry["id"]: entry for entry in entries}
    r69 = by_id.get("R69") or {}
    elements = [atom["element"] for atom in r69.get("atoms", [])]
    electrons = sum({"Si": 14, "H": 1}[element] for element in elements)
    check("R69 is SiH2 with H2, charge 0 and multiplicity 1 from its electron count",
          sorted(r69.get("smiles", [])) == sorted(["[SiH2]", "[H][H]"])
          and r69.get("charge") == 0
          and r69.get("multiplicity") == electrons % 2 + 1 == 1,
          f"{r69.get('smiles')} charge {r69.get('charge')} mult {r69.get('multiplicity')} "
          f"electrons {electrons}")
    r1 = by_id.get("R1") or {}
    partner_charges = [sum(atom.GetFormalCharge() for atom in Chem.MolFromSmiles(smiles).GetAtoms())
                       for smiles in r1.get("smiles", [])]
    check("R1's aminoborane partners are zwitterions each with charge 0",
          len(partner_charges) == 2 and set(partner_charges) == {0}
          and r1.get("charge") == 0, f"{r1.get('smiles')} {partner_charges}")

    text = subprocess.run([sys.executable, str(runner), "--benchmark", "--list"],
                          capture_output=True, text=True)
    lines = text.stdout.splitlines()
    check("the text listing says the counts first and names every entry",
          text.returncode == 0 and lines
          and lines[0].startswith("86 entries: 59 in scope, 27 out of scope; 14 reactant pairs")
          and sum(1 for line in lines if line[:1] == "R") == 86,
          f"{(text.stdout + text.stderr)[:300]}")


def test_the_benchmark_set_leaves_the_scenarios_alone():
    print("\n#259: the set's directory is not a scenario, so --list reads the same")
    import subprocess
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    folder = repo / "docs" / "skill-evals"
    runner = folder / "run.py"
    done = subprocess.run([sys.executable, str(runner), "--list"],
                          capture_output=True, text=True)
    names = [line.split(":", 1)[0] for line in done.stdout.splitlines() if ":" in line]
    files = sorted(path.stem for path in folder.glob("*.json"))
    check("--list names exactly the top-level scenario files, and no set",
          done.returncode == 0 and names == files,
          f"{names[:4]}… vs {files[:4]}…: {done.stdout[-200:]}")
    check("the benchmark's set and its record sit in their own directory",
          (folder / "benchmark" / "reactions.json").is_file()
          and "benchmark" not in names, f"{names}")


def test_the_benchmark_listing_needs_no_rdkit():
    print("\n#259: the listing reads the set with the standard library alone")
    import subprocess
    import sys
    import textwrap
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    runner = repo / "docs" / "skill-evals" / "run.py"
    probe = textwrap.dedent("""
        import runpy, sys

        class Refuse:
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] == "rdkit":
                    raise ImportError(f"forbidden import: {name}")
                return None

        sys.meta_path.insert(0, Refuse())
        sys.argv = ["run.py", "--benchmark", "--list", "--json"]
        runpy.run_path(%r, run_name="__main__")
    """) % str(runner)
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True)
    check("--benchmark --list runs with rdkit refused",
          done.returncode == 0 and '"entries": 86' in done.stdout.replace("\n", ""),
          f"{done.returncode} {(done.stdout + done.stderr)[-400:]}")


def test_the_benchmark_converter_converts_a_reactions_file():
    print("\n#259: the converter writes the scopes, forming bonds and bond states it "
          "is given, and refuses an unbalanced reaction")
    import json
    import subprocess
    import sys
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    converter = repo / "docs" / "skill-evals" / "benchmark" / "convert.py"
    # One bimolecular reaction -- ethene plus H2, both H atoms formed onto the
    # two carbons -- and one unimolecular one -- H2O2's O-O bond broken -- with
    # the states and forming bonds written here, not read from the converter.
    reactions = "\n".join([
        "B1 [CH2:1]=[CH2:2].[H:3][H:4]>>[H:3][CH2:1][CH2:2][H:4]",
        "U1 [H:1][O:2][O:3][H:4]>>[H:1][O:2].[O:3][H:4]",
    ]) + "\n"
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        source, out = base / "reactions.txt", base / "set.json"
        source.write_text(reactions)
        done = subprocess.run([sys.executable, str(converter), str(source),
                               "--out", str(out)], capture_output=True, text=True)
        try:
            document = json.loads(out.read_text())
        except (OSError, ValueError):
            document = {}
        entries = {entry["id"]: entry for entry in document.get("entries", [])}
        check("the converter writes both entries", done.returncode == 0 and len(entries) == 2,
              f"{done.returncode} {(done.stdout + done.stderr)[-300:]}")
        bimolecular = entries.get("B1") or {}
        states = {(tuple(bond["atoms"]), bond["state"]) for bond in bimolecular.get("bonds", [])}
        check("the bimolecular entry is in scope with both formed bonds between the partners",
              bimolecular.get("scope") == "in"
              and bimolecular.get("forming_bonds") == [[1, 3], [2, 4]], f"{bimolecular}")
        check("its kept bond is the C=C pair, its formed bonds the two H's on the "
              "carbons, and the H-H bond broken",
              states == {((1, 2), "kept"), ((1, 3), "formed"), ((2, 4), "formed"),
                         ((3, 4), "broken")}, f"{states}")
        check("its partners are unmapped, implicit-hydrogen, canonical SMILES",
              bimolecular.get("smiles") == ["C=C", "[H][H]"]
              and bimolecular.get("pair_key") == "C=C.[H][H]", f"{bimolecular.get('smiles')}")
        check("its charge is 0 and its multiplicity 1 by the electron count (6+6+1+1 = 14)",
              (bimolecular.get("charge"), bimolecular.get("multiplicity")) == (0, 1),
              f"{bimolecular.get('charge')} {bimolecular.get('multiplicity')}")
        unimolecular = entries.get("U1") or {}
        states = {(tuple(bond["atoms"]), bond["state"]) for bond in unimolecular.get("bonds", [])}
        check("the unimolecular entry is out of scope with the reason one reactant",
              unimolecular.get("scope") == "out"
              and unimolecular.get("reason") == "one reactant"
              and unimolecular.get("forming_bonds") == [], f"{unimolecular}")
        check("its only change is the broken O-O bond",
              states == {((1, 2), "kept"), ((3, 4), "kept"), ((2, 3), "broken")}, f"{states}")

        unbalanced = base / "unbalanced.txt"
        unbalanced.write_text("Z9 [CH3:1][CH2:2]>>[CH3:1][CH2:9]\n")
        refused = subprocess.run([sys.executable, str(converter), str(unbalanced),
                                  "--out", str(base / "refused.json")],
                                 capture_output=True, text=True)
        check("an unbalanced reaction exits non-zero and names the reaction",
              refused.returncode != 0 and "Z9" in (refused.stdout + refused.stderr)
              and not (base / "refused.json").exists(),
              f"{refused.returncode} {(refused.stdout + refused.stderr)[-200:]}")


def test_the_benchmark_solution_set_is_valid():
    print("\n#282: solution.json holds 18 balanced entries of one inter-partner "
          "bond each, under water")
    import json
    import sys
    from pathlib import Path

    from rdkit import Chem

    repo = Path(__file__).resolve().parents[1]
    folder = repo / "docs" / "skill-evals" / "benchmark"
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import convert

    document = json.loads((folder / "solution.json").read_text())
    entries = document["entries"]
    check("the set files says it is orcamon's own data",
          "orcamon's own data" in document.get("notice", "")
          and (document.get("source") or {}).get("file")
          == "docs/skill-evals/benchmark/solution.txt", f"{document.get('notice')}")
    check("18 entries, every one in scope", len(entries) == 18
          and {entry["scope"] for entry in entries} == {"in"},
          f"{len(entries)} {[entry['id'] for entry in entries[:3]]}")
    params = Chem.SmilesParserParams()
    params.removeHs = False
    problems = []
    for entry in entries:
        mapped = entry["mapped"]
        expected = convert.convert_reaction(entry["id"], mapped)
        reproduced = {key: value for key, value in entry.items()
                      if key not in ("mapped", "solvent", "barrierless")}
        if reproduced != expected:
            problems.append(f"{entry['id']}: the converter does not reproduce it")
        pieces = [piece for piece in mapped.split(">>", 1)[0].split(".") if piece]
        if len(pieces) != 2:
            problems.append(f"{entry['id']}: {len(pieces)} reactant molecules")
            continue
        partners = []
        for piece in pieces:
            mol = Chem.MolFromSmiles(piece, params)
            for atom in mol.GetAtoms():
                atom.SetAtomMapNum(0)
            partners.append(Chem.MolToSmiles(Chem.RemoveHs(mol)))
        if partners != entry["smiles"]:
            problems.append(f"{entry['id']}: its reactants are {partners}, "
                            f"not {entry['smiles']}")
        if len(entry["forming_bonds"]) != 1:
            problems.append(f"{entry['id']}: {len(entry['forming_bonds'])} "
                            f"forming bonds")
        if entry["solvent"] != "water":
            problems.append(f"{entry['id']}: solvent {entry['solvent']!r}")
        if not isinstance(entry["barrierless"], bool):
            problems.append(f"{entry['id']}: barrierless is not a boolean")
    check("every entry is balanced, lists its two partners, forms exactly one "
          "bond between them, names water and a boolean barrierless flag",
          not problems, f"{problems[:6]}")
    check("barrierless is false for all 18, the person's to change",
          {entry["barrierless"] for entry in entries} == {False},
          f"{ {entry['id']: entry['barrierless'] for entry in entries} }")


def test_the_benchmark_solution_arm_plans_alpb():
    print("\n#282: the solution set's plan carries ALPB(water) on every "
          "keyword line and --solvent water on the CREST and docking lines")
    import json
    import re
    import shlex
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    solution = repo / "docs" / "skill-evals" / "benchmark" / "solution.json"
    done = _bench_arm(repo, "--entries", "S1", "--set", str(solution),
                      "--peak-guess")
    check("the S1 plan is printed", done.returncode == 0,
          (done.stdout + done.stderr)[-400:])
    lines = [line for line in done.stdout.splitlines()
             if line.startswith("orcamon ")]
    keywords = [line for line in lines if "--keywords" in line]
    docks = [line for line in lines if line.startswith("orcamon dock")]
    check("every --keywords line carries ALPB(water)",
          keywords and all("ALPB(water)" in line for line in keywords),
          f"{[line for line in keywords if 'ALPB(water)' not in line][:3]}")
    check("the docking line carries --solvent water",
          docks and "--solvent water" in docks[0], f"{docks[:1]}")

    r1 = _bench_arm(repo, "--entries", "R1", "--peak-guess")
    check("R1's gas-phase plan has no ALPB keyword and no --solvent",
          r1.returncode == 0 and "ALPB" not in r1.stdout
          and "--solvent" not in r1.stdout,
          f"{[line for line in r1.stdout.splitlines() if 'ALPB' in line or '--solvent' in line][:2]}")

    # A flexible solution partner gets a CREST line, and it carries the solvent.
    flexible = None
    for entry_id in ("S11", "S15", "S16", "S18", "S3"):
        dry = _bench_arm(repo, "--entries", entry_id, "--set", str(solution),
                             "--peak-guess")
        if any("--crest" in line for line in dry.stdout.splitlines()):
            flexible = (entry_id, dry)
            break
    check("one solution entry has a CREST line, which carries --solvent water",
          flexible is not None
          and any("--crest" in line and "--solvent water" in line
                  for line in flexible[1].stdout.splitlines()),
          f"{flexible[0] if flexible else 'none: no flexible entry in the set'}")

    # Every line of S1's plan runs past argument checking, as the TS-tools
    # arm's test does.
    values = {"END": "1.4000", "START": "2.1000", "K": "5", "N": "6", "P": "1",
              "IRC_RC_POINT": "2", "IRC_PC_POINT": "8", "MODE": "6",
              "OPT_TIMEOUT": "1", "PUSH_TIMEOUT": "1", "TS_TIMEOUT": "1",
              "NEB_TIMEOUT": "1", "IRC_TIMEOUT": "1", "DOCK_TIMEOUT": "1",
              "CREST_TIMEOUT": "1", "ALIGNED_TIMEOUT": "1",
              "TARGET_TIMEOUT": "1"}

    def fill(line):
        parts = re.split(r"('[^']*')", line)
        filled = []
        for part in parts:
            if part.startswith("'"):
                filled.append(part)
                continue
            for name, value in values.items():
                part = re.sub(rf"\b{name}\b", value, part)
            filled.append(part)
        return "".join(filled)

    def checkable(line, tree, env):
        """Whether the jobs a line addresses are in the state its command
        needs: a refusal on an unfinished synthetic tree is the tree's state,
        not the line's arguments."""
        argv = shlex.split(line)
        if argv[1] == "new":
            return True
        jobs = argv[2:4] if argv[1] == "dock" else argv[2:3]
        for job in jobs:
            shown = subprocess.run(["orcamon", "show", job, "--json"], cwd=tree,
                                   env=env, capture_output=True, text=True,
                                   timeout=60)
            try:
                document = json.loads(shown.stdout)
            except ValueError:
                return False
            status = ((document or {}).get("job") or {}).get("status")
            if status != "finished" and not job.startswith("partners/"):
                return False
        return True

    def refused_for_arguments(ran, line, tree, env):
        text = (ran.stdout + ran.stderr).lower()
        if ran.returncode != 2:
            return False
        if ("usage:" in text or "unrecognized arguments" in text
                or "the following arguments are required" in text):
            return True
        return "orcamon:" in text and checkable(line, tree, env)

    problems = []
    with _bench_orcamon_on_path(repo, None) as env:
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "tree"
            tree.mkdir()
            for line in done.stdout.splitlines():
                if line.startswith("mkdir "):
                    subprocess.run(shlex.split(line), cwd=tree, check=False)
                    continue
                if not line.startswith("orcamon "):
                    continue
                ran = subprocess.run(fill(line), shell=True, cwd=tree, env=env,
                                     capture_output=True, text=True, timeout=120)
                if refused_for_arguments(ran, line, tree, env):
                    problems.append(f"{line} -> "
                                    f"{(ran.stdout + ran.stderr)[:200]}")
    check("no printed line is refused by argparse or by a handler", not problems,
          f"{problems[:3]}")


def test_the_benchmark_scores_the_solution_barrierless_rule():
    print("\n#282: a barrierless entry's barrierless verdict is a hit, another "
          "entry's is a stage, and a TS's matching IRC is a hit")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        barrierless = _bench_entry("T1", _BENCH_ATOMS, _BENCH_BONDS,
                                   smiles=("CO", "[H][H]"), forming=[[1, 5]])
        barrierless["barrierless"] = True
        barrierless["solvent"] = "water"
        not_barrierless = _bench_entry("T2", _BENCH_ATOMS, _BENCH_BONDS,
                                       smiles=("CO", "[H][H]"), forming=[[1, 5]])
        not_barrierless["barrierless"] = False
        not_barrierless["solvent"] = "water"
        ts_hit = _bench_entry("T3", _BENCH_ATOMS, _BENCH_BONDS,
                              smiles=("CO", "[H][H]"), forming=[[1, 5]])
        ts_hit["barrierless"] = False
        ts_hit["solvent"] = "water"
        setfile = _bench_set(root, [barrierless, not_barrierless, ts_hit])

        outcomes = root / "outcomes.jsonl"

        def score(entry, barrierless_tree, name):
            base = root / name
            base.mkdir()
            tree, _ = _bench_plain_tree(base, entry=entry)
            if barrierless_tree:
                _bench_opt(tree, "ec-1/opt", _BENCH_RC)
                _bench_opt(tree, "ec-1/aligned", _BENCH_PC)
            done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                              "--entry", entry["id"], "--set", str(setfile),
                              "--outcomes", str(outcomes), "--json")
            return ((_bench_json(done) or {}).get("entries") or [{}])[0]

        first = score(barrierless, True, "barrierless")
        second = score(not_barrierless, True, "not-barrierless")
        third = score(ts_hit, False, "ts-hit")
        check("a barrierless entry ending barrierless, product reached is a hit",
              first.get("verdict") == "hit", f"{first}")
        check("the same for an entry that is not barrierless is not a hit: its "
              "stage is barrierless, product reached",
              second.get("verdict") == "barrierless, product reached",
              f"{second}")
        check("a non-barrierless entry whose IRC matches is a hit",
              third.get("verdict") == "hit", f"{third}")

        out = root / "record"
        done = _bench_cli(repo, "--benchmark", "--record", "--outcomes",
                          str(outcomes), "--set", str(setfile), "--out", str(out))
        check("the record is written", done.returncode == 0,
              (done.stdout + done.stderr)[-300:])
        data = json.loads((out / "record.json").read_text())
        stages = data["arms"]["procedure"]["stages"]
        check("the record counts the two hits and the barrierless stage",
              stages["hit"] == 2 and stages["barrierless, product reached"] == 1,
              f"{stages}")
        check("the solution record's header names ALPB(water) and has no "
              "TS-tools figure",
              data["header"]["solvent"] == "ALPB(water)"
              and "success rate" not in data["terms"]
              and "95%" not in data["terms"], f"{data['header']['solvent']} "
              f"{data['terms'][:80]}")
        text = (out / "record.md").read_text()
        check("the Markdown says no entry is out of scope and names ALPB(water)",
              "No entry is out of scope." in text and "ALPB(water)" in text,
              text[-500:])
        values = ("-123.456789", "-987.65", "4.32109")
        import re
        long_decimals = [match for match in re.findall(r"\d+\.\d{6,}",
                                                       text + json.dumps(data))]
        check("the solution record holds counts and stage names only",
              all(value not in text for value in values) and not long_decimals,
              f"{long_decimals[:4]}")


def _bench_cli(repo, *args, timeout=300):
    import subprocess
    import sys
    return subprocess.run(
        [sys.executable, str(repo / "docs" / "skill-evals" / "run.py"), *args],
        capture_output=True, text=True, timeout=timeout)


def _bench_json(done):
    import json
    try:
        return json.loads(done.stdout)
    except ValueError:
        return None


def _bench_json_file(path):
    import json
    from pathlib import Path
    return json.loads(Path(path).read_text())


def _bench_plain_tree(root, entry=None, entry_id="T1"):
    """The plain-hit tree: two partner drafts, a coarse scan with an interior
    maximum, a passing TS, and an RC and a PC with no imaginary mode. The TS
    mode moves atoms 0 and 4, the reacting pair the scan's input names."""
    tree = root / "tree"
    tree.mkdir()
    for side in ("a", "b"):
        _bench_job(tree, f"partners/{side}", "! XTB", _BENCH_RC[:1])
    _bench_scan(tree, "ec-1", [-75.0] * 7 + [-74.9] + [-75.0] * 8)
    _bench_ts(tree, "ec-1/ts", _BENCH_RC, amplitudes={
        6: [-0.30, 0.0, 0.0, 0.20, 0.0, 0.0, 0.20, 0.0, 0.0, 0.10, 0.0, 0.0,
            0.50, 0.0, 0.0]})
    _bench_opt(tree, "ec-1/ts/RC", _BENCH_RC)
    _bench_opt(tree, "ec-1/ts/PC", _BENCH_PC)
    if entry is None:
        entry = _bench_entry(entry_id, _BENCH_ATOMS, _BENCH_BONDS,
                             smiles=("CO", "[H][H]"), forming=[[1, 5]])
    _bench_write_set(tree, "ec-1", entry)
    return tree, entry


def test_the_benchmark_scores_a_plain_hit():
    print("\n#260: a passing TS whose RC-to-PC changes are the entry's is a hit")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree, entry = _bench_plain_tree(root)
        setfile = _bench_set(root, [entry])
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile))
        check("the scorer exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-400:])
        check("the verdict is hit and names ec-1/ts",
              "T1  hit  ec-1/ts" in done.stdout, done.stdout[-300:])
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        document = _bench_json(done) or {}
        result = (document.get("entries") or [{}])[0]
        check("the document says hit, from ec-1/ts, with the scan's pair",
              result.get("verdict") == "hit" and result.get("ts") == "ec-1/ts"
              and result.get("reacting_pair") == [0, 4], f"{result}")


def test_the_benchmark_scores_through_symmetry():
    print("\n#260: a TS that moves the other of two equivalent hydrogens is a hit")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    # C0 carries two equivalent H's, H1 and H2; O3 approaches one of them.
    # The entry names H2 as the one that moves; the tree moves H1.
    # The tree moves H1 (atom 1) onto the O: C0-H1 breaks, O3-H1 forms, and
    # the other hydrogen (atom 2) stays on the carbon. The entry names its
    # own H2 as the one that moves, so only symmetry makes the two the same.
    atoms = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0), ("H", -0.55, 0.94, 0.0),
             ("O", 4.00, 0.0, 0.0)]
    entry = _bench_entry(
        "S1", [(1, "C", 0), (2, "H", 0), (3, "H", 0), (4, "O", 1)],
        [(1, 2, "broken"), (1, 3, "kept"), (2, 4, "formed")],
        smiles=("[CH2]", "O"), forming=[[2, 4]])
    # The tree's RC and PC: H1 (atom 1) moves onto the O, H2 stays on the C.
    tree_rc = atoms
    tree_pc = [("C", 0.0, 0.0, 0.0), ("H", 1.75, 0.70, 0.0),
               ("H", -0.55, 0.94, 0.0), ("O", 2.50, 1.30, 0.0)]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree = root / "tree"
        tree.mkdir()
        for side in ("a", "b"):
            _bench_job(tree, f"partners/{side}", "! XTB", atoms[:1])
        _bench_scan(tree, "ec-1", [-75.0] * 7 + [-74.9] + [-75.0] * 8, pair=(1, 3),
                    atoms=atoms)
        _bench_ts(tree, "ec-1/ts", tree_rc,
                  amplitudes={6: [0.0, 0.0, 0.0, 0.30, 0.0, 0.0, 0.0, 0.0, 0.0,
                                  0.50, 0.0, 0.0]})
        _bench_opt(tree, "ec-1/ts/RC", tree_rc)
        _bench_opt(tree, "ec-1/ts/PC", tree_pc)
        _bench_write_set(tree, "ec-1", entry)
        setfile = _bench_set(root, [entry])
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "S1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("the swapped equivalent hydrogen is the same reaction",
              result.get("verdict") == "hit", f"{result} {done.stderr[-300:]}")


def test_the_benchmark_scores_a_degenerate_exchange():
    print("\n#260: an H exchange whose product graph is its reactant graph is scored "
          "on its bond changes")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    atoms = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0), ("H", -0.55, 0.94, 0.0),
             ("C", 5.00, 0.0, 0.0), ("H", 6.09, 0.0, 0.0), ("H", 4.45, 0.94, 0.0)]
    entry = _bench_entry(
        "D1", [(1, "C", 0), (2, "H", 0), (3, "H", 0), (4, "C", 1), (5, "H", 1),
               (6, "H", 1)],
        # H2 and H6 exchange places: C0-H3 and C4-H5 are kept, C0-H2 and
        # C4-H6 break, C0-H6 and C4-H2 form.
        [(1, 3, "kept"), (4, 5, "kept"), (1, 2, "broken"), (4, 6, "broken"),
         (1, 6, "formed"), (2, 4, "formed")],
        smiles=("C", "C"), forming=[[1, 6], [2, 4]])

    def exchanged():
        # The exchange, as a PC: atom 2 moves onto C4 and atom 6 onto C0.
        return [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0), ("H", -0.55, 0.94, 0.0),
                ("C", 5.00, 0.0, 0.0), ("H", 6.09, 0.0, 0.0), ("H", 4.45, 0.94, 0.0)]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setfile = _bench_set(root, [entry])
        tree, = [root / "tree"]
        tree.mkdir()
        for side in ("a", "b"):
            _bench_job(tree, f"partners/{side}", "! XTB", atoms[:1])
        _bench_scan(tree, "ec-1", [-75.0] * 7 + [-74.9] + [-75.0] * 8, pair=(2, 5),
                    atoms=atoms)
        # The moving hydrogen is atom 2 in the tree's numbering (H2 leaving
        # C0 for C4), and atom 5 (H6) leaving C4 for C0.
        moved = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0), ("H", 3.91, 0.0, 0.0),
                 ("C", 5.00, 0.0, 0.0), ("H", 6.09, 0.0, 0.0), ("H", -1.09, 0.0, 0.0)]
        _bench_ts(tree, "ec-1/ts", atoms, amplitudes={
            6: [0.5, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                0.0, 0.0, 0.0, 0.5, 0.0, 0.0]})
        _bench_opt(tree, "ec-1/ts/RC", atoms)
        _bench_opt(tree, "ec-1/ts/PC", moved)
        _bench_write_set(tree, "ec-1", entry)
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree), "--entry",
                          "D1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("the right atoms moving is a hit although the product graph is the "
              "reactant graph", result.get("verdict") == "hit",
              f"{result} {done.stderr[-300:]}")

        # The PC is the RC with no bond change: another reaction, changes listed.
        _bench_opt(tree, "ec-1/ts/PC", atoms)
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree), "--entry",
                          "D1", "--set", str(setfile))
        check("the RC as its own product is another reaction, its changes listed",
              "D1  another reaction" in done.stdout
              and "formed none; broken none" in done.stdout,
              done.stdout[-400:])

        # A different, non-equivalent H moves: C0's H1 goes to C4 instead, so
        # the two carbons no longer each keep two hydrogens.
        moved = [("C", 0.0, 0.0, 0.0), ("H", 3.91, 0.0, 0.0), ("H", -0.55, 0.94, 0.0),
                 ("C", 5.00, 0.0, 0.0), ("H", 6.09, 0.0, 0.0), ("H", 4.45, 0.94, 0.0)]
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree), "--entry",
                          "D1", "--set", str(setfile))
        check("a non-equivalent hydrogen moving is another reaction",
              "D1  another reaction" in done.stdout, done.stdout[-300:])


def test_the_benchmark_scores_the_product_graph_diagnostic():
    print("\n#260: a product graph reached by other bond changes is another reaction, "
          "and the diagnostic says the product matches")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree, entry = _bench_plain_tree(root)
        # The reactant complex holds an H3-H4 contact (0.75 A) that the
        # product complex does not: the product graph is the entry's own, but
        # it is reached by forming C-H4 AND breaking H3-H4, which the entry's
        # bond changes do not have.
        held = list(_BENCH_RC)
        held[4] = ("H", 2.26, 0.75, 0.0)
        _bench_opt(tree, "ec-1/ts/RC", held)
        _bench_opt(tree, "ec-1/ts/PC", _BENCH_PC)
        setfile = _bench_set(root, [entry])
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("the verdict is another reaction", result.get("verdict") == "another reaction",
              f"{result} {done.stderr[-300:]}")
        check("the diagnostic says the product graph matches",
              result.get("product_graph_matches") is True, f"{result}")
        check("its bond changes are listed as element pairs",
              result.get("other_changes") and result["other_changes"][0]["formed"]
              == [["C", "H"]] and result["other_changes"][0]["broken"] == [["H", "H"]],
              f"{result.get('other_changes')}")
        text = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile))
        check("the text names the diagnostic too",
              "product graph matches: yes" in text.stdout, text.stdout[-300:])


def test_the_benchmark_gates_a_ts_both_ways():
    print("\n#260: the gate needs one imaginary mode that moves the reacting pair")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree, entry = _bench_plain_tree(root)
        setfile = _bench_set(root, [entry])
        _bench_ts(tree, "ec-1/ts", _BENCH_RC, imaginary=(-150.0, -90.0))
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("two imaginary modes fail the gate",
              result.get("verdict") == "gate failed", f"{result}")

        # More than 8 atoms, with both pair atoms out of the top 8: nine other
        # atoms move more than either of them.
        atoms = list(_BENCH_RC) + [("He", 10.0 + 2.0 * index, 0.0, 0.0)
                                   for index in range(9)]
        _bench_job(tree, "partners/c", "! XTB", atoms[:1])
        tree / "ec-1/ts" / "job.out"
        _bench_ts(tree, "ec-1/ts", atoms, amplitudes={
            6: [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                0.0, 0.0, 0.0] + [0.9, 0.0, 0.0] * 9})
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("a mode whose top 8 lacks a pair atom fails the gate",
              result.get("verdict") == "gate failed", f"{result}")

        # A hydrogen transfer: the set's hydrogen (4) carries the mode, and
        # its carbon partner barely moves, below the nine He atoms (#284).
        _bench_ts(tree, "ec-1/ts", atoms, amplitudes={
            6: [0.01, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                1.0, 0.0, 0.0] + [0.3, 0.0, 0.0] * 9})
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("a mode led by a hydrogen the set moves passes the gate",
              result.get("verdict") == "hit", f"{result}")
        # The same, led by H2, a hydrogen no change of the set names.
        _bench_ts(tree, "ec-1/ts", atoms, amplitudes={
            6: [0.01, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                0.0, 0.0, 0.0] + [0.3, 0.0, 0.0] * 9})
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("a mode led by a hydrogen outside the set still fails the gate",
              result.get("verdict") == "gate failed", f"{result}")

        # A second imaginary mode under 50 cm-1 is a soft mode, as at the
        # endpoints: the TS is judged by its one stiff mode (#284).
        _bench_ts(tree, "ec-1/ts", _BENCH_RC, imaginary=(-150.0, -14.0), amplitudes={
            6: [-0.30, 0.0, 0.0, 0.20, 0.0, 0.0, 0.20, 0.0, 0.0, 0.10, 0.0, 0.0,
                0.50, 0.0, 0.0]})
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("one stiff mode beside a -14 cm-1 soft mode passes the gate",
              result.get("verdict") == "hit", f"{result}")

        # No frequency block at all.
        _bench_ts(tree, "ec-1/ts", _BENCH_RC, block=False)
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("a TS with no frequency block fails the gate",
              result.get("verdict") == "gate failed", f"{result}")


def _bench_staged_entry(formed=1, entry_id="T1"):
    """The plain system's entry with `formed` formed bonds: the first is the
    Reacting pair, C0-H4; the second is O1-H4."""
    bonds = [bond for bond in _BENCH_BONDS if bond[2] != "formed"]
    forming = [[1, 5]][:formed]
    bonds = bonds + [(1, 5, "formed")]
    if formed > 1:
        forming.append([2, 5])
        bonds.append((2, 5, "formed"))
    return _bench_entry(entry_id, _BENCH_ATOMS, bonds, smiles=("CO", "[H][H]"),
                        forming=forming)


def _bench_push_fallback(tree, entry, energies=None, aligned=-75.02,
                         source=_BENCH_RC, target=_BENCH_PC):
    """A matched Target complex, a NEB-TS that fails the gate, and a push
    profile of S and s1..s6 whose energies `energies` gives (the default
    rises to its last step)."""
    _bench_opt(tree, "ec-1/aligned", source, energy=aligned)
    _bench_opt(tree, "ec-1/target", target)
    _bench_ts(tree, "ec-1/ts", source, imaginary=(-150.0, -90.0))
    if energies is None:
        energies = [-75.01 + index * 0.01 for index in range(6)]
    for step, energy in enumerate(energies, 1):
        _bench_opt(tree, f"ec-1/push/s{step}", source, energy=energy)
    return tree


def test_the_benchmark_scorer_stage_order():
    print("\n#278: the scorer's stages are the ticket's, in order, and a tree "
          "reaching each new stage is scored to it")
    import sys
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import scorer

    check("the stages are the ticket's, least advanced first",
          scorer.STAGES == ("job failed", "built failed", "no stable product",
                            "no barrier", "barrierless, product reached",
                            "gate failed", "endpoints failed",
                            "another reaction", "hit"),
          f"{scorer.STAGES}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def score(name, tree, entry):
            setfile = _bench_set(root / name, [entry]) if not (
                root / name / "set.json").exists() else root / name / "set.json"
            done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                              "--entry", entry["id"], "--set", str(setfile), "--json")
            return ((_bench_json(done) or {}).get("entries") or [{}])[0]

        # built failed: propose --resolve refused this EC.
        base = root / "built"
        base.mkdir()
        tree, entry = _bench_plain_tree(base, entry=_bench_staged_entry())
        (tree / "ec-1" / "set.json").unlink()
        (tree / "ec-1" / "set.refused").write_text(
            "the encounter complex has 8 atoms and the two partners 9\n")
        result = score("built", tree, entry)
        check("a refused resolve is built failed with its reason",
              result.get("verdict") == "built failed"
              and result.get("reason") ==
              "the encounter complex has 8 atoms and the two partners 9",
              f"{result}")

        # no stable product: a two-bond Target complex that reverted.
        base = root / "revert"
        base.mkdir()
        entry = _bench_staged_entry(2)
        tree, _ = _bench_plain_tree(base, entry=entry)
        _bench_opt(tree, "ec-1/aligned", _BENCH_RC)
        _bench_opt(tree, "ec-1/target", _BENCH_RC)
        result = score("revert", tree, entry)
        check("a reverted two-bond Target is no stable product",
              result.get("verdict") == "no stable product", f"{result}")

        # no barrier: the push profile's highest energy is its last step.
        base = root / "flat"
        base.mkdir()
        entry = _bench_staged_entry(1)
        tree, _ = _bench_plain_tree(base, entry=entry)
        _bench_push_fallback(tree, entry)
        result = score("flat", tree, entry)
        check("a push profile whose highest energy is its last step is no barrier",
              result.get("verdict") == "no barrier"
              and "push" in (result.get("reason") or ""), f"{result}")

        # barrierless, product reached: the Aligned EC is already the set's.
        base = root / "aligned"
        base.mkdir()
        entry = _bench_staged_entry(1)
        tree, _ = _bench_plain_tree(base, entry=entry)
        _bench_opt(tree, "ec-1/opt", _BENCH_RC)
        _bench_opt(tree, "ec-1/aligned", _BENCH_PC)
        result = score("aligned", tree, entry)
        check("an Aligned EC that matches the set is barrierless, product reached",
              result.get("verdict") == "barrierless, product reached", f"{result}")

        # gate failed: two imaginary modes.
        base = root / "gate"
        base.mkdir()
        entry = _bench_staged_entry(1)
        tree, _ = _bench_plain_tree(base, entry=entry)
        _bench_ts(tree, "ec-1/ts", _BENCH_RC, imaginary=(-150.0, -90.0))
        result = score("gate", tree, entry)
        check("TS jobs that all fail the gate are gate failed",
              result.get("verdict") == "gate failed", f"{result}")

        # endpoints failed: a PC with one imaginary mode and no -2.
        base = root / "endpoints"
        base.mkdir()
        entry = _bench_staged_entry(1)
        tree, _ = _bench_plain_tree(base, entry=entry)
        _bench_opt(tree, "ec-1/ts/PC", _BENCH_PC,
                   values=[0.0] * 6 + [-80.0] + [30.0 + i for i in range(8)])
        result = score("endpoints", tree, entry)
        check("a passing TS whose endpoint keeps a mode is endpoints failed",
              result.get("verdict") == "endpoints failed", f"{result}")

        # another reaction: an RC that is its own PC.
        base = root / "other"
        base.mkdir()
        entry = _bench_staged_entry(1)
        tree, _ = _bench_plain_tree(base, entry=entry)
        _bench_opt(tree, "ec-1/ts/PC", _BENCH_RC)
        result = score("other", tree, entry)
        check("RC and PC with no bond change are another reaction",
              result.get("verdict") == "another reaction", f"{result}")

        # hit: the plain tree.
        base = root / "hit"
        base.mkdir()
        entry = _bench_staged_entry(1)
        tree, _ = _bench_plain_tree(base, entry=entry)
        result = score("hit", tree, entry)
        check("the plain tree is a hit", result.get("verdict") == "hit", f"{result}")


def test_the_benchmark_scorer_uses_the_packages_ec_stage():
    print("\n#313: the scorer defines no EC stage classification of its own; "
          "it imports the package's, and its stage names come from there too")
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import scorer

    from orcamon.core import explore

    source = (repo / "docs" / "skill-evals" / "benchmark" / "scorer.py").read_text()
    check("scorer.py defines no EC stage classification of its own",
          "def _ec_stage" not in source and "def reacted_changes" not in source,
          "scorer.py still defines its own stage logic")
    check("it uses the package's classification and stage names",
          getattr(scorer, "ec_stage", None) is getattr(explore, "ec_stage", None)
          and getattr(scorer, "STAGES", None) is getattr(explore, "STAGES", None)
          and getattr(scorer, "rank", None) is getattr(explore, "rank", None),
          f"{getattr(scorer, 'ec_stage', None)} {getattr(scorer, 'STAGES', None)}")


def test_the_benchmark_scores_a_reacted_ec_as_barrierless():
    print("\n#283: a resolve refused because the EC already holds the set's product "
          "is barrierless, product reached, and only a barrierless entry calls it "
          "a hit")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def resolved_tree(directory, ent):
            """The partner drafts, an EC whose optimisation is the entry's
            product, and the partner set `propose --resolve` reads."""
            tree = root / directory
            tree.mkdir()
            for side in ("a", "b"):
                _bench_job(tree, f"partners/{side}", "! XTB", _BENCH_RC[:1])
            _bench_opt(tree, "ec-1/opt", _bench_pair_atoms(1.52))
            return tree, _bench_write_set(tree, "partner", ent, resolved=False)

        def score(name, tree, ent):
            (root / name).mkdir(parents=True, exist_ok=True)
            setfile = _bench_set(root / name, [ent])
            done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                              "--entry", ent["id"], "--set", str(setfile), "--json")
            return ((_bench_json(done) or {}).get("entries") or [{}])[0]

        def refuse(tree, partner_set):
            code, out, err = _orcamon(["--root", str(tree), "--liveness", "mtime",
                                       "--no-cache", "propose", "--resolve",
                                       "ec-1/opt", "--set", str(partner_set),
                                       "--out", str(tree / "ec-1" / "set.json")])
            (tree / "ec-1" / "set.json").unlink(missing_ok=True)
            (tree / "ec-1" / "set.refused").write_text(
                (out + err).strip()[-300:] + "\n")
            return code, out, err

        entry = _bench_pair_entry("T1", _BENCH_METHANE, _BENCH_METHANE,
                                  [[1, 6]], ("C", "C"))
        tree, partner_set = resolved_tree("product", entry)
        code, out, err = refuse(tree, partner_set)
        check("the EC whose own optimisation formed the set's product is refused "
              "with its own reason",
              code == 2 and "already holds the set's product" in (out + err),
              f"exit {code} {(out + err).strip()[:200]}")
        for barrierless, wanted in ((False, "barrierless, product reached"),
                                    (True, "hit")):
            chosen = dict(entry, solvent="water", barrierless=barrierless)
            result = score(f"solution-{barrierless}", tree, chosen)
            check(f"a solution entry with barrierless {barrierless} is scored {wanted}",
                  result.get("verdict") == wanted, f"{result}")

        (root / "plan").mkdir()
        setfile = _bench_set(root / "plan", [entry])
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "T1",
                          "--set", str(setfile))
        check("the arm's plan names the same stage, not built failed",
              "barrierless, product reached: " in done.stdout
              and "already holds the set's product" in done.stdout,
              (done.stdout + done.stderr)[-300:])

        extra = _bench_arm_entry()
        tree, partner_set = resolved_tree("extra", extra)
        code, out, err = refuse(tree, partner_set)
        check("an EC with one formed bond but not the product keeps the old reason",
              code == 2 and "the complex has reacted" in (out + err)
              and "already holds the set's product" not in (out + err),
              f"exit {code} {(out + err).strip()[:200]}")
        result = score("extra-set", tree, extra)
        check("and that EC is another reaction, its bonds named (#297)",
              result.get("verdict") == "another reaction"
              and result.get("reached") == "built failed"
              and (result.get("other_changes") or [{}])[0].get("ts") == "ec-1/opt",
              f"{result}")

        # A second EC that reached the set's product with no barrier is the
        # level's answer, and the EC that reacted otherwise stopped before it.
        (tree / "ec-2").mkdir()
        (tree / "ec-2" / "set.refused").write_text(
            "orcamon: ec-2/opt already holds the set's product\n")
        result = score("extra-and-product", tree, extra)
        check("an EC that reacted into another product does not outrank one that "
              "reached the product with no barrier",
              result.get("verdict") == "barrierless, product reached", f"{result}")


def test_the_benchmark_arm_dry_prints_the_set_chain_in_order():
    print("\n#289: the dry plan prints the push, the Target complex and the "
          "fallback in order, for a one-bond and a two-bond set")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        one = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE,
                                [[1, 6]], ("C", "C"))
        two = _bench_pair_entry("S3", _BENCH_METHANE, _BENCH_METHANE,
                                [[1, 6], [2, 6]], ("C", "C"))
        for entry in (one, two):
            entry["mapped"] = "[CH4:1].[CH4:2]>>[CH3:1][CH3:2]"
        one_set = _bench_set(root, [one])
        (root / "two").mkdir()
        two_set = _bench_set(root / "two", [two])

        def plan(entry_id, setfile):
            done = _bench_arm(repo, "--entries", entry_id, "--set", str(setfile),
                              "--peak-guess")
            return done.stdout.splitlines()

        order = [
            "orcamon propose partners/A partners/B --mapped",
            "orcamon derive ec --point",
            "orcamon propose --resolve ec-1/opt --out ec-1/set.json",
        ]
        for step in range(1, 7):
            previous = "ec-1/opt" if step == 1 else f"ec-1/align/s{step - 1}"
            order.append(f"orcamon derive {previous} --from-set ec-1/set.json "
                         f"--stage aligned --push {step}/6 --push-start ec-1/opt")
        order += [
            "orcamon derive ec-1/aligned-constrained --like ec-1/opt",
            "orcamon changes ec-1/opt ec-1/aligned --against",
        ]
        for step in range(1, 7):
            previous = "ec-1/aligned" if step == 1 else f"ec-1/push/s{step - 1}"
            order.append(f"orcamon derive {previous} --from-set ec-1/set.json "
                         f"--stage target --push {step}/6 "
                         f"--push-start ec-1/aligned")
        order += [
            "orcamon derive ec-1/push/s6 --like ec-1/opt",
            "orcamon changes ec-1/aligned ec-1/target --against",
            "orcamon derive ec-1/aligned --like ec-1/opt --neb-ts ec-1/target "
            "--neb-images 8",
            "orcamon derive ec-1/ts --irc",
            "orcamon changes ec-1/ts/RC ec-1/ts/PC --against",
            "orcamon derive ec-1/push/sK --like ec-1/opt",
            "orcamon derive ec-1/push/ts --irc",
            "orcamon changes ec-1/push/ts/RC ec-1/push/ts/PC --against",
        ]
        for entry_id, setfile in (("S2", one_set), ("S3", two_set)):
            lines = plan(entry_id, setfile)
            positions = []
            for prefix in order:
                index = next((index for index, line in enumerate(lines)
                              if line.startswith(prefix)), None)
                positions.append((prefix, index))
            check(f"{entry_id}: every line is printed, in the ticket's order",
                  all(index is not None for _prefix, index in positions)
                  and [index for _prefix, index in positions]
                  == sorted(index for _prefix, index in positions),
                  f"{[(prefix, index) for prefix, index in positions if index is None]} "
                  f"{[index for _prefix, index in positions]}")
            check(f"{entry_id}: no target-constrained, coarse, fine or scan job "
                  f"is printed",
                  not any("target-constrained" in line or "scan/" in line
                          or "coarse" in line or "fine" in line for line in lines),
                  f"{[line for line in lines if 'scan/' in line][:3]}")
            check(f"{entry_id}: the fallback guesses a push step and writes under "
                  f"ec-1/push/ts",
                  any("--draft ec-1/push/ts" in line and "OptTS Freq" in line
                      for line in lines),
                  f"{[line for line in lines if 'push/ts' in line][:3]}")
        one_lines = plan("S2", one_set)
        check("the push starts from the Aligned EC, and s6 from s5",
              any(line.startswith("orcamon derive ec-1/aligned --from-set "
                                  "ec-1/set.json --stage target --push 1/6")
                  for line in one_lines)
              and any(line.startswith("orcamon derive ec-1/push/s5 --from-set "
                                      "ec-1/set.json --stage target --push 6/6")
                      for line in one_lines), one_lines[-8:])
        check("the push's jobs come before the NEB-TS, which comes before the "
              "fallback",
              next(index for index, line in enumerate(one_lines)
                   if "--push 6/6" in line)
              < next(index for index, line in enumerate(one_lines)
                     if "--neb-ts" in line)
              < next(index for index, line in enumerate(one_lines)
                     if "--draft ec-1/push/ts" in line),
              one_lines[-6:])


def test_the_benchmark_arm_plan_matches_the_full_plan():
    print("\n#289: a tree's next line is the full plan's own, byte for byte, at "
          "the start of the push and at each push step")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    entry = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE, [[1, 6]],
                              ("C", "C"))
    entry["mapped"] = "[CH4:1].[CH4:2]>>[CH3:1][CH3:2]"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setfile = _bench_set(root, [entry])
        full = _bench_arm(repo, "--entries", "S2", "--set", str(setfile),
                          "--peak-guess").stdout

        def full_line(prefix):
            return _bench_plan_line(full, prefix)

        def tree_with(name, finished):
            tree = root / name
            tree.mkdir()
            _bench_chain_ready(tree, entry, aligned=2.00, target=None)
            for step in range(1, finished + 1):
                _bench_opt(tree, f"ec-1/push/s{step}", _bench_pair_atoms(2.00))
            return tree

        tree = tree_with("aligned", 0)
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        check("a tree finished through the Aligned EC prints the full plan's s1 "
              "line",
              _bench_plan_line(done.stdout, "orcamon derive ec-1/aligned "
                                            "--from-set")
              == full_line("orcamon derive ec-1/aligned --from-set"),
              f"{done.stdout[-400:]}")

        tree = tree_with("s5", 5)
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        check("a tree finished through push/s5 prints the full plan's s6 line",
              _bench_plan_line(done.stdout, "orcamon derive ec-1/push/s5 "
                                            "--from-set")
              == full_line("orcamon derive ec-1/push/s5 --from-set"),
              f"{done.stdout[-400:]}")

        tree = tree_with("s6", 6)
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        check("a tree finished through push/s6 prints its target line",
              _bench_plan_line(done.stdout, "orcamon derive ec-1/push/s6 --like")
              == full_line("orcamon derive ec-1/push/s6 --like"),
              f"{done.stdout[-400:]}")


def _bench_fallback_tree(root, entry, energies, target_atoms, aligned=-75.02,
                         passed=False):
    """A tree whose Target complex matched, whose NEB-TS passed or failed its
    gate, and whose push steps carry `energies`."""
    tree = root / "tree"
    tree.mkdir(parents=True)
    _bench_chain_ready(tree, entry, aligned=2.00, target=None)
    _bench_opt(tree, "ec-1/aligned", _bench_pair_atoms(2.00), energy=aligned)
    _bench_opt(tree, "ec-1/target", target_atoms)
    for step, energy in enumerate(energies, 1):
        _bench_opt(tree, f"ec-1/push/s{step}", _bench_pair_atoms(1.52),
                   energy=energy)
    if passed:
        _bench_ts(tree, "ec-1/ts", _bench_pair_atoms(1.52),
                  amplitudes=_BENCH_TS_MODE)
    else:
        _bench_ts(tree, "ec-1/ts", _bench_pair_atoms(1.52),
                  imaginary=(-150.0, -90.0))
    return tree


def test_the_benchmark_arm_guesses_the_fallback_step():
    print("\n#289: the fallback's guess is the push's highest interior step, and a "
          "profile highest at S or sN is no barrier, for either set size")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        cases = (
            ("one", _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE,
                                      [[1, 6]], ("C", "C")),
             _bench_pair_atoms(1.40)),
            ("two", _bench_pair_entry("S3", _BENCH_METHANE, _BENCH_METHANE,
                                      [[1, 6], [2, 6]], ("C", "C")),
             None),
        )
        two_target = _bench_pair_atoms(1.52)
        two_target[1] = ("H", 0.90, 0.0, 0.0)
        energies = {
            "s4": [-75.01, -75.00, -74.99, -74.98, -74.99, -75.00],
            "tie": [-75.01, -74.98, -75.00, -74.98, -75.00, -75.01],
            "s6": [-75.06, -75.05, -75.04, -75.03, -75.02, -75.01],
            "start": [-75.03, -75.04, -75.05, -75.06, -75.07, -75.08],
        }
        for label, entry, target_atoms in cases:
            target_atoms = target_atoms or two_target
            base = root / label
            base.mkdir(parents=True)
            setfile = _bench_set(base, [entry])

            def plan(name, chosen, aligned=-75.02, passed=False):
                tree = _bench_fallback_tree(base / name, entry, chosen,
                                            target_atoms, aligned=aligned,
                                            passed=passed)
                return _bench_arm(repo, "--tree", str(tree), "--entries",
                                  entry["id"], "--set", str(setfile))

            done = plan("s4", energies["s4"])
            line = _bench_plan_line(done.stdout,
                                    "orcamon derive ec-1/push/s4 --like")
            check(f"{label}: the highest interior step s4 is the guess",
                  line != "" and "OptTS Freq" in line, done.stdout[-400:])
            check(f"{label}: the guess carries --like ec-1/opt and writes "
                  f"ec-1/push/ts",
                  "--like ec-1/opt" in line and "--draft ec-1/push/ts" in line,
                  line)

            done = plan("tie", energies["tie"])
            check(f"{label}: a tie between s2 and s4 picks s2",
                  _bench_plan_line(done.stdout,
                                   "orcamon derive ec-1/push/s2 --like") != ""
                  and _bench_plan_line(done.stdout,
                                       "orcamon derive ec-1/push/s4 --like") == "",
                  done.stdout[-400:])

            done = plan("s6", energies["s6"], aligned=-75.10)
            check(f"{label}: a profile highest at s6 is no barrier, with no "
                  f"push/ts line",
                  "# ec-1: no barrier: " in done.stdout
                  and "--draft ec-1/push/ts" not in done.stdout,
                  done.stdout[-400:])

            done = plan("start", energies["start"], aligned=-75.00)
            check(f"{label}: a profile whose highest is S is no barrier too",
                  "# ec-1: no barrier: " in done.stdout
                  and "--draft ec-1/push/ts" not in done.stdout,
                  done.stdout[-400:])

            done = plan("passed", energies["s4"], passed=True)
            check(f"{label}: a NEB-TS that passes the gate prints no fallback line",
                  "--draft ec-1/push/ts" not in done.stdout,
                  done.stdout[-400:])


def test_the_benchmark_arm_fallback_takes_the_unconstrained_input():
    print("\n#289: the fallback's --like takes ec-G/opt, so the OptTS holds no "
          "Constraints and keeps the chain's MaxIter")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    entry = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE, [[1, 6]],
                              ("C", "C"))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setfile = _bench_set(root, [entry])
        tree = _bench_fallback_tree(
            root / "tree", entry, [-75.01, -75.00, -74.99, -74.98, -74.99, -75.00],
            _bench_pair_atoms(1.40))
        # The guess's input holds the push's Constraints group; the optimised
        # EC's holds MaxIter and none.
        guess = tree / "ec-1" / "push" / "s4" / "job.inp"
        guess.write_text(guess.read_text().replace(
            "* xyz", "%geom\n  Constraints\n    { B 0 5 1.900 C }\n  end\n"
                     "  MaxIter 400\nend\n* xyz", 1))
        opt = tree / "ec-1" / "opt" / "job.inp"
        opt.write_text(opt.read_text().replace(
            "* xyz", "%geom\n  MaxIter 400\nend\n* xyz", 1))
        _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                   "--set", str(setfile))
        draft = tree / "ec-1" / "push" / "ts" / "job.inp"
        text = draft.read_text() if draft.is_file() else ""
        document = json.loads((tree / "ec-1" / "set.json").read_text())
        atoms = sorted({atom for pair in document["resolved"]["changes"]
                        for atom in pair})
        ts_line = next((line for line in text.splitlines()
                        if line.startswith("!")), "")
        check("the draft's ! line is the fallback's OptTS Freq",
              "OptTS Freq" in ts_line, f"{ts_line} {text[-300:]}")
        check("the draft carries no Constraints group",
              "Constraints" not in text, text[-400:])
        check("it keeps the optimised EC's MaxIter 400",
              "  MaxIter 400\n" in text, text[-400:])
        check("one %geom block, with Calc_Hess true and every changed atom once, "
              "ascending",
              text.lower().count("%geom") == 1
              and "  Calc_Hess true\n" in text
              and f"  TS_Active_Atoms {{{' '.join(str(a) for a in atoms)}}} end\n"
                  in text, text[-400:])


def test_the_benchmark_gate_reads_the_sets_changes():
    print("\n#278: the gate takes the set's changes, so a broken bond inside a "
          "partner opens it and the Reacting pair alone does not close it")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # The set forms C0-H4 and breaks O1-H3 inside partner A. The TS mode
        # moves O1 and H3 (the broken bond) but not the Reacting pair.
        atoms = [(1, "C", 0), (2, "O", 0), (3, "H", 0), (4, "H", 0), (5, "H", 1)]
        bonds = [(1, 2, "kept"), (1, 4, "kept"), (2, 3, "broken"), (1, 5, "formed")]
        entry = _bench_entry("G1", atoms, bonds, smiles=("CO", "[H][H]"),
                             forming=[[1, 5]])
        tree = root / "tree"
        tree.mkdir()
        for side in ("a", "b"):
            _bench_job(tree, f"partners/{side}", "! XTB", _BENCH_RC[:1])
        _bench_scan(tree, "ec-1", [-75.0] * 7 + [-74.9] + [-75.0] * 8)
        _bench_write_set(tree, "ec-1", entry)
        # Atom 1 (O) and atom 2 (H) move; the set's broken bond is 1-2.
        _bench_ts(tree, "ec-1/ts", _BENCH_RC, amplitudes={
            6: [0.0, 0.0, 0.0, 0.5, 0.0, 0.0, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0,
                0.0, 0.0, 0.0]})
        _bench_opt(tree, "ec-1/ts/RC", _BENCH_RC)
        _bench_opt(tree, "ec-1/ts/PC", _BENCH_RC)
        setfile = _bench_set(root, [entry])
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "G1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("the broken bond inside a partner passes the gate",
              result.get("verdict") == "another reaction", f"{result}")


def test_the_benchmark_scores_a_barrierless_neb_path():
    print("\n#278: a NEB path whose highest image is an end, with a matched Target, "
          "is barrierless, product reached")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree, entry = _bench_plain_tree(root)
        _bench_opt(tree, "ec-1/aligned", _BENCH_RC)
        _bench_opt(tree, "ec-1/target", _BENCH_PC)
        # The NEB path's frames: the highest image is the last, so the path
        # reaches the product with no maximum. Every energy is written here.
        trajectory = "".join(
            _bench_frame(_BENCH_RC, f"E {-75.00 - 0.01 * index:.2f} frame")
            for index in range(3))
        (tree / "ec-1" / "ts" / "job_MEP_trj.xyz").write_text(trajectory)
        out = tree / "ec-1" / "ts" / "job.out"
        out.write_text(out.read_text()
                       + "Current trajectory will be written to      .... "
                         "job_MEP_trj.xyz\n")
        setfile = _bench_set(root, [entry])
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("the NEB path with no maximum is barrierless, product reached",
              result.get("verdict") == "barrierless, product reached", f"{result}")


def test_the_benchmark_fails_on_endpoints():
    print("\n#260: an endpoint that keeps an imaginary mode fails, and its -2 fixes it; "
          "#284: a mode under 50 cm-1 is a loose complex's soft mode and passes")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree, entry = _bench_plain_tree(root)
        setfile = _bench_set(root, [entry])
        _bench_opt(tree, "ec-1/ts/PC", _BENCH_PC,
                   values=[0.0] * 6 + [-40.0] + [30.0 + index for index in range(8)])
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("a PC whose only imaginary mode is -40 cm-1 scores, as a soft mode",
              result.get("verdict") == "hit", f"{result}")
        _bench_opt(tree, "ec-1/ts/PC", _BENCH_PC,
                   values=[0.0] * 6 + [-80.0] + [30.0 + index for index in range(8)])
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("a PC with a -80 cm-1 mode and no -2 is endpoints failed",
              result.get("verdict") == "endpoints failed", f"{result}")
        _bench_opt(tree, "ec-1/ts/PC-2", _BENCH_PC)
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("a clean PC-2 is what scores", result.get("verdict") == "hit", f"{result}")


def test_the_benchmark_reads_no_barrier():
    print("\n#288: the push profile says when the fallback found no barrier; the "
          "scan is not read")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    entry = _bench_staged_entry(1)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def scored(name, tree):
            setfile = _bench_set(root / name, [entry])
            done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                              "--entry", "T1", "--set", str(setfile), "--json")
            return ((_bench_json(done) or {}).get("entries") or [{}])[0]

        def tree_with(name, energies, aligned=-75.02):
            base = root / name
            base.mkdir()
            tree, _ = _bench_plain_tree(base, entry=entry)
            return _bench_push_fallback(tree, entry, energies=energies,
                                        aligned=aligned)

        rising = [-75.01 + index * 0.01 for index in range(6)]
        result = scored("last", tree_with("last", rising))
        check("a push profile whose highest energy is s6 is no barrier",
              result.get("verdict") == "no barrier", f"{result}")
        check("its reason is the push profile's, not a missing encounter complex",
              "push" in (result.get("reason") or ""), f"{result}")

        below = [-75.03, -75.025, -75.02, -75.015, -75.01, -75.005]
        result = scored("start", tree_with("start", below, aligned=-75.00))
        check("a push profile whose highest energy is S is no barrier",
              result.get("verdict") == "no barrier"
              and "S" in (result.get("reason") or ""), f"{result}")

        interior = [-75.015, -75.010, -74.990, -75.000, -75.005, -75.010]
        result = scored("interior", tree_with("interior", interior))
        check("an interior push maximum leaves the stage gate failed",
              result.get("verdict") == "gate failed", f"{result}")

        base = root / "none"
        base.mkdir()
        tree, _ = _bench_plain_tree(base, entry=entry)
        _bench_opt(tree, "ec-1/aligned", _BENCH_RC)
        _bench_opt(tree, "ec-1/target", _BENCH_PC)
        _bench_ts(tree, "ec-1/ts", _BENCH_RC, imaginary=(-150.0, -90.0))
        result = scored("none", tree)
        check("a tree with no push step offers no no-barrier",
              result.get("verdict") == "gate failed", f"{result}")

        # A one-bond set with a coarse scan whose highest point is its last,
        # and nothing else: the scan no longer makes a stage.
        scan = root / "scan"
        scan.mkdir()
        tree = scan / "tree"
        tree.mkdir()
        for side in ("a", "b"):
            _bench_job(tree, f"partners/{side}", "! XTB", _BENCH_RC[:1])
        _bench_scan(tree, "ec-1", [-75.0 + index * 0.01 for index in range(16)])
        _bench_write_set(tree, "ec-1", entry)
        result = scored("scan", tree)
        check("a lone coarse scan is no stage, so the tree names no encounter complex",
              result.get("verdict") == "no barrier"
              and result.get("reason") == "no encounter complex", f"{result}")

        # A second EC whose NEB-TS passes and whose endpoints match is still
        # the run's hit.
        hit = root / "second"
        hit.mkdir()
        tree, _ = _bench_plain_tree(hit, entry=entry)
        _bench_push_fallback(tree, entry)
        _bench_write_set(tree, "ec-2", entry)
        _bench_ts(tree, "ec-2/ts", _BENCH_RC, amplitudes={
            6: [-0.30, 0.0, 0.0, 0.20, 0.0, 0.0, 0.20, 0.0, 0.0, 0.10, 0.0, 0.0,
                0.50, 0.0, 0.0]})
        _bench_opt(tree, "ec-2/ts/RC", _BENCH_RC)
        _bench_opt(tree, "ec-2/ts/PC", _BENCH_PC)
        result = scored("second", tree)
        check("the second EC's hit is the run's",
              result.get("verdict") == "hit" and result.get("ts") == "ec-2/ts",
              f"{result}")


def test_the_benchmark_scores_a_fallback_ts():
    print("\n#288: the push's fallback TS is read under push/ts and scored like a "
          "NEB-TS TS")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    entry = _bench_staged_entry(2)
    mode = {6: [-0.30, 0.0, 0.0, 0.20, 0.0, 0.0, 0.20, 0.0, 0.0, 0.10, 0.0, 0.0,
                0.50, 0.0, 0.0]}
    # The second formed bond is O1-H4, so the matched Target complex puts H4
    # between C0 and O1.
    target = list(_BENCH_RC)
    target[4] = ("H", 0.65, 0.0, 0.0)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def tree_with(name):
            base = root / name
            base.mkdir()
            tree, _ = _bench_plain_tree(base, entry=entry)
            _bench_push_fallback(tree, entry, target=target)
            _bench_ts(tree, "ec-1/push/ts", _BENCH_RC, amplitudes=mode)
            return tree

        def scored(name, tree):
            setfile = _bench_set(root / name, [entry])
            done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                              "--entry", "T1", "--set", str(setfile), "--json")
            return ((_bench_json(done) or {}).get("entries") or [{}])[0]

        tree = tree_with("hit")
        _bench_opt(tree, "ec-1/push/ts/RC", _BENCH_RC)
        _bench_opt(tree, "ec-1/push/ts/PC", target)
        result = scored("hit", tree)
        check("a passing fallback TS whose RC/PC are the set is a hit naming it",
              result.get("verdict") == "hit"
              and result.get("ts") == "ec-1/push/ts", f"{result}")

        tree = tree_with("other")
        _bench_opt(tree, "ec-1/push/ts/RC", _BENCH_RC)
        _bench_opt(tree, "ec-1/push/ts/PC", _BENCH_RC)
        result = scored("other", tree)
        check("a fallback TS of another reaction is another reaction naming it",
              result.get("verdict") == "another reaction"
              and result.get("ts") == "ec-1/push/ts", f"{result}")

        tree = tree_with("endpoints")
        _bench_opt(tree, "ec-1/push/ts/RC", _BENCH_RC)
        _bench_opt(tree, "ec-1/push/ts/PC", target,
                   values=[0.0] * 6 + [-80.0] + [30.0 + index for index in range(8)])
        result = scored("endpoints", tree)
        check("a fallback TS whose endpoint keeps an imaginary mode is endpoints "
              "failed", result.get("verdict") == "endpoints failed", f"{result}")


def test_the_benchmark_push_start_follows_the_drift_rule():
    print("\n#288: S is the Aligned EC, or its constrained job once a forming pair "
          "is past its sum + 2.0 A")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    entry = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE, [[1, 6]],
                              ("C", "C"))
    # The formed C-C bond's covalent sum is 2 x 0.76 = 1.52; past 3.52 A the
    # Aligned EC has drifted and the constrained job is S.
    drifted = _RADIUS_C + _RADIUS_C + 2.0
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def tree_with(name, aligned_distance):
            base = root / name
            base.mkdir()
            tree = base / "tree"
            tree.mkdir()
            for side in ("a", "b"):
                _bench_job(tree, f"partners/{side}", "! XTB", _BENCH_RC[:1])
            _bench_opt(tree, "ec-1/opt", _bench_pair_atoms(2.00))
            _bench_write_set(tree, "ec-1", entry)
            _bench_opt(tree, "ec-1/aligned-constrained", _bench_pair_atoms(2.00),
                       energy=-74.980)
            _bench_opt(tree, "ec-1/aligned",
                       _bench_pair_atoms(aligned_distance), energy=-75.020)
            _bench_opt(tree, "ec-1/target", _bench_pair_atoms(1.52), energy=-75.050)
            _bench_ts(tree, "ec-1/ts", _bench_pair_atoms(1.52),
                      imaginary=(-150.0, -90.0))
            for step, energy in enumerate(
                    [-75.015, -75.010, -74.990, -75.000, -75.005, -75.010], 1):
                _bench_opt(tree, f"ec-1/push/s{step}", _bench_pair_atoms(1.52),
                           energy=energy)
            return tree

        def scored(name, tree):
            setfile = _bench_set(root / name, [entry]) if not (
                root / name / "set.json").exists() else root / name / "set.json"
            done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                              "--entry", "S2", "--set", str(setfile), "--json")
            return ((_bench_json(done) or {}).get("entries") or [{}])[0]

        result = scored("drift", tree_with("drift", drifted + 0.18))
        check("a drifted Aligned EC makes S the constrained job, whose highest "
              "energy is no barrier",
              result.get("verdict") == "no barrier", f"{result}")

        result = scored("calm", tree_with("calm", 2.00))
        check("an undrifted tree keeps S at the Aligned EC, so s3 is an interior "
              "maximum and the stage is gate failed",
              result.get("verdict") == "gate failed", f"{result}")


def test_the_benchmark_no_barrier_leaves_the_other_stages_alone():
    print("\n#288: the push profile only replaces gate failed; a hit, a barrierless "
          "path, a revert and a run's limit keep their stages")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    entry = _bench_staged_entry(1)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def scored(name, tree):
            setfile = _bench_set(root / name, [entry])
            done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                              "--entry", "T1", "--set", str(setfile), "--json")
            return ((_bench_json(done) or {}).get("entries") or [{}])[0]

        def profile(tree):
            for step, energy in enumerate(
                    [-75.01, -75.02, -75.03, -75.04, -75.05, -75.06], 1):
                _bench_opt(tree, f"ec-1/push/s{step}", _BENCH_RC, energy=energy)
            return tree

        # A passing NEB-TS with matching endpoints is still the hit, whatever
        # the push profile says.
        base = root / "hit"
        base.mkdir()
        tree, _ = _bench_plain_tree(base, entry=entry)
        _bench_opt(tree, "ec-1/aligned", _BENCH_RC)
        _bench_opt(tree, "ec-1/target", _BENCH_PC)
        profile(tree)
        result = scored("hit", tree)
        check("a passing TS whose IRC matches still scores hit",
              result.get("verdict") == "hit", f"{result}")

        # The NEB path's highest image is an end, with a matched Target.
        base = root / "neb"
        base.mkdir()
        tree, _ = _bench_plain_tree(base, entry=entry)
        _bench_opt(tree, "ec-1/aligned", _BENCH_RC)
        _bench_opt(tree, "ec-1/target", _BENCH_PC)
        trajectory = "".join(
            _bench_frame(_BENCH_RC, f"E {-75.00 - 0.01 * index:.2f} frame")
            for index in range(3))
        (tree / "ec-1" / "ts" / "job_MEP_trj.xyz").write_text(trajectory)
        out = tree / "ec-1" / "ts" / "job.out"
        out.write_text(out.read_text()
                       + "Current trajectory will be written to      .... "
                         "job_MEP_trj.xyz\n")
        profile(tree)
        result = scored("neb", tree)
        check("a barrierless NEB path still scores barrierless, product reached",
              result.get("verdict") == "barrierless, product reached", f"{result}")

        # A Target complex that reverted stays no stable product.
        base = root / "revert"
        base.mkdir()
        tree, _ = _bench_plain_tree(base, entry=entry)
        _bench_opt(tree, "ec-1/aligned", _BENCH_RC)
        _bench_opt(tree, "ec-1/target", _BENCH_RC)
        profile(tree)
        result = scored("revert", tree)
        check("a reverted Target complex still scores no stable product",
              result.get("verdict") == "no stable product", f"{result}")

        # A run's own limit still overrides a push profile with no maximum.
        base = root / "limit"
        base.mkdir()
        tree, _ = _bench_plain_tree(base, entry=entry)
        _bench_opt(tree, "ec-1/aligned", _BENCH_RC)
        _bench_opt(tree, "ec-1/target", _BENCH_PC)
        _bench_ts(tree, "ec-1/ts", _BENCH_RC, imaginary=(-150.0, -90.0))
        profile(tree)
        (tree / "run.json").write_text(json.dumps({"limit": "ec-1/push/s4"}))
        result = scored("limit", tree)
        check("a run.json limit still overrides the stage",
              result.get("verdict") == "limit"
              and result.get("job") == "ec-1/push/s4", f"{result}")


def test_the_benchmark_a_revert_is_no_stable_product_for_every_set_size():
    print("\n#288: a reverted Target complex is no stable product for a one-bond set "
          "too")
    import shutil
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for formed, label in ((1, "one"), (2, "two")):
            base = root / label
            base.mkdir()
            entry = _bench_staged_entry(formed)
            tree, _ = _bench_plain_tree(base, entry=entry)
            _bench_opt(tree, "ec-1/aligned", _BENCH_RC)
            _bench_opt(tree, "ec-1/target", _BENCH_RC)
            shutil.rmtree(tree / "ec-1" / "ts")
            setfile = _bench_set(base, [entry])
            done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                              "--entry", "T1", "--set", str(setfile), "--json")
            result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
            check(f"a reverted {label}-bond Target complex with no TS is no stable "
                  f"product",
                  result.get("verdict") == "no stable product", f"{result}")


def test_the_benchmark_a_revert_scores_the_push_fallback():
    print("\n#284: after a reverted Target complex the fallback TS is scored, and "
          "so is a NEB-TS to another minimum it reverted to, but not to S")
    import shutil
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    entry = _bench_staged_entry(1)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def scored(name, tree):
            setfile = _bench_set(root / name, [entry])
            done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                              "--entry", "T1", "--set", str(setfile), "--json")
            return ((_bench_json(done) or {}).get("entries") or [{}])[0]

        def reverted(name):
            base = root / name
            base.mkdir()
            tree, _ = _bench_plain_tree(base, entry=entry)
            _bench_opt(tree, "ec-1/aligned", _BENCH_RC)
            _bench_opt(tree, "ec-1/target", _BENCH_RC)
            return tree

        # The plain tree's passing TS and endpoints, moved under push/ts.
        tree = reverted("hit")
        (tree / "ec-1" / "push").mkdir(exist_ok=True)
        shutil.move(str(tree / "ec-1" / "ts"), str(tree / "ec-1" / "push" / "ts"))
        result = scored("hit", tree)
        check("a passing fallback TS after a revert scores hit through push/ts",
              result.get("verdict") == "hit" and result.get("ts") == "ec-1/push/ts",
              f"{result}")

        # A fallback TS with two imaginary modes fails the gate.
        tree = reverted("gate")
        shutil.rmtree(tree / "ec-1" / "ts")
        _bench_ts(tree, "ec-1/push/ts", _BENCH_RC, imaginary=(-150.0, -90.0))
        result = scored("gate", tree)
        check("a fallback TS that fails the gate after a revert is gate failed",
              result.get("verdict") == "gate failed", f"{result}")

        # A Target complex that reverted to another minimum: H4 bonded to
        # H2, not to C0. The plain tree's passing NEB-TS and endpoints stay
        # under ec-1/ts.
        elsewhere = list(_BENCH_RC)
        elsewhere[4] = ("H", -1.40, 1.20, 0.0)
        tree = reverted("neb")
        _bench_opt(tree, "ec-1/target", elsewhere)
        result = scored("neb", tree)
        check("a passing NEB-TS after a revert to another minimum is scored "
              "through ec-1/ts",
              result.get("verdict") == "hit" and result.get("ts") == "ec-1/ts"
              and result.get("target") is False, f"{result}")

        # A Target complex back at S got no NEB-TS: a leftover ec-1/ts is not
        # read.
        tree = reverted("back")
        result = scored("back", tree)
        check("a NEB-TS after a revert to S is not scored",
              result.get("verdict") == "no stable product", f"{result}")


def test_the_benchmark_scorer_reads_no_scan_path():
    print("\n#288: the scorer names no scan path, and the stages and the record's "
          "order are unchanged")
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    source = (repo / "docs" / "skill-evals" / "benchmark" / "scorer.py").read_text()
    check("the scorer names no ec-G/scan path",
          "scan/" not in source,
          [line for line in source.splitlines() if "scan/" in line])
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import record, scorer
    check("the record's stage order is the scorer's, unchanged",
          record.STAGE_ORDER == scorer.STAGES, f"{record.STAGE_ORDER} {scorer.STAGES}")


def test_the_benchmark_reports_built_failed():
    print("\n#260: a draft the set disagrees with, or a missing one, is built failed")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree, entry = _bench_plain_tree(root)
        setfile = _bench_set(root, [entry])
        _bench_job(tree, "partners/b", "! XTB", _BENCH_RC[:1], mult=3)
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile))
        check("a multiplicity the set disagrees with is built failed, both named",
              "T1  built failed" in done.stdout and "multiplicity 3 (orcamon)" in done.stdout
              and "1 (set)" in done.stdout, done.stdout[-400:])

        import shutil
        shutil.rmtree(tree / "partners" / "b")
        _bench_job(tree, "partners/a", "! XTB", _BENCH_RC[:1])
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile))
        check("a missing partner draft is built failed",
              "T1  built failed" in done.stdout and "missing" in done.stdout,
              done.stdout[-300:])


def test_the_benchmark_reports_a_limit():
    print("\n#260: a run record's limit names its job, unless a TS already decided it")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree, entry = _bench_plain_tree(root)
        setfile = _bench_set(root, [entry])
        (tree / "run.json").write_text(json.dumps({"limit": "ec-1/ts"}))
        # No TS passes, so the limit is the run's outcome.
        _bench_ts(tree, "ec-1/ts", _BENCH_RC, block=False)
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("the limit is the verdict, naming the job",
              result.get("verdict") == "limit" and result.get("job") == "ec-1/ts",
              f"{result}")
        _bench_ts(tree, "ec-1/ts", _BENCH_RC, amplitudes={
            6: [-0.30, 0.0, 0.0, 0.20, 0.0, 0.0, 0.20, 0.0, 0.0, 0.10, 0.0, 0.0,
                0.50, 0.0, 0.0]})
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("a hit already in the tree wins over the limit",
              result.get("verdict") == "hit", f"{result}")


def test_the_benchmark_scores_out_of_scope():
    print("\n#260: a unimolecular entry is out of scope, with its reason, and no tree read")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    entry = _bench_entry("U1", [(1, "C", 0), (2, "H", 0)],
                         [(1, 2, "kept")], smiles=("C",), scope="out",
                         reason="one reactant")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setfile = _bench_set(root, [entry])
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(root / "nowhere"),
                          "--entry", "U1", "--set", str(setfile))
        check("the verdict is out of scope with its reason",
              "U1  out of scope: one reactant" in done.stdout, done.stdout[-300:])
        check("no tree is needed, so a missing one is not an error", done.returncode == 0,
              (done.stdout + done.stderr)[-300:])


def test_the_benchmark_resumes_from_its_store():
    print("\n#260: an outcome store's finished run is not scored again")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree, entry = _bench_plain_tree(root)
        setfile = _bench_set(root, [entry])
        outcomes = root / "outcomes.jsonl"
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile),
                          "--outcomes", str(outcomes))
        check("the first scoring writes the store", done.returncode == 0
              and len(outcomes.read_text().splitlines()) == 1, done.stdout[-300:])
        # Make the tree a miss: the store's verdict must stand.
        _bench_ts(tree, "ec-1/ts", _BENCH_RC, imaginary=(-150.0, -90.0))
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile),
                          "--outcomes", str(outcomes))
        check("the second scoring prints the stored verdict as finished",
              "T1  hit" in done.stdout and "(finished, not re-scored)" in done.stdout,
              done.stdout[-400:])
        check("the store still holds one line", len(outcomes.read_text().splitlines()) == 1,
              outcomes.read_text())


def test_the_benchmark_scores_every_entry_from_bonds():
    print("\n#260: every in-scope entry of the set scores a hit from its own bonds, "
          "renumbered, and a moved formed bond is another reaction")
    import json
    import random
    import tempfile
    import time
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    document = json.loads((repo / "docs" / "skill-evals" / "benchmark"
                           / "reactions.json").read_text())
    in_scope = [entry for entry in document["entries"] if entry["scope"] == "in"]
    skipped, problems, moved_problems = [], [], []
    started = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        rng = random.Random(20261025)
        for entry in in_scope:
            order = [atom["map"] for atom in sorted(entry["atoms"],
                                                    key=lambda atom: atom["map"])]
            # A random renumbering: the scorer never assumes the set's order.
            shuffled = list(order)
            rng.shuffle(shuffled)
            at = {number: position for position, number in enumerate(shuffled)}
            elements = [None] * len(order)
            for atom in entry["atoms"]:
                elements[at[atom["map"]]] = atom["element"]
            rc = [[at[bond["atoms"][0]], at[bond["atoms"][1]]]
                  for bond in entry["bonds"] if bond["state"] != "formed"]
            pc = [[at[bond["atoms"][0]], at[bond["atoms"][1]]]
                  for bond in entry["bonds"] if bond["state"] != "broken"]
            bonds_file = root / "bonds.json"
            bonds_file.write_text(json.dumps({"elements": elements, "rc": rc, "pc": pc}))
            done = _bench_cli(repo, "--benchmark", "--bonds", str(bonds_file),
                              "--entry", entry["id"], "--json")
            result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
            if result.get("verdict") != "hit":
                problems.append(f"{entry['id']}: {result.get('verdict')} "
                                f"{done.stderr[-150:]}")
                continue
            # Move one formed bond's far end to an atom of another element
            # that neither end is bonded to in the RC or the PC.
            formed = [bond for bond in entry["bonds"] if bond["state"] == "formed"]
            adjacency = {}
            for one, other in rc + pc:
                adjacency.setdefault(one, set()).add(other)
                adjacency.setdefault(other, set()).add(one)
            chosen = None
            for first, second in (formed[0]["atoms"], list(reversed(formed[0]["atoms"]))):
                keep_end, moved_end = at[first], at[second]
                bonded = adjacency.get(keep_end, set()) | adjacency.get(moved_end, set())
                targets = [index for index, element in enumerate(elements)
                           if index not in (keep_end, moved_end) and index not in bonded
                           and element != elements[moved_end]]
                if targets:
                    chosen = (keep_end, moved_end, targets[0])
                    break
            if chosen is None:
                skipped.append(entry["id"])
                continue
            # Replace the formed bond (keep_end, moved_end) with
            # (keep_end, target), bonded to neither end in the RC or the PC.
            keep_end, moved_end, target = chosen
            pc_moved = [pair for pair in pc
                        if not (keep_end in pair and moved_end in pair)]
            pc_moved.append([keep_end, target])
            bonds_file.write_text(json.dumps({"elements": elements, "rc": rc,
                                              "pc": pc_moved}))
            done = _bench_cli(repo, "--benchmark", "--bonds", str(bonds_file),
                              "--entry", entry["id"], "--json")
            result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
            if result.get("verdict") != "another reaction":
                moved_problems.append(f"{entry['id']} moved: {result.get('verdict')}")
        elapsed = time.time() - started
    check("every in-scope entry scores a hit from its own bonds, renumbered",
          not problems, f"{problems[:6]}")
    check("a formed bond moved to another element is another reaction",
          not moved_problems, f"{moved_problems[:6]}")
    check("the comparisons take under 60 seconds", elapsed < 60, f"{elapsed:.1f}s")
    if skipped:
        print(f"  (no other-element atom to move a formed bond to: {', '.join(skipped)})")


def test_the_benchmark_takes_bonds_from_connectivity():
    print("\n#260: the scorer's bonds are connectivity's, at 1.2 times the Cordero sum")
    import subprocess
    import sys
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    # Three carbons in a row: 0-1 at 1.15 x (0.76 + 0.76) = 1.748 A is a bond
    # by orcamon's rule; 1-2 at 1.25 x = 1.900 A is not.
    atoms = [("C", 0.0, 0.0, 0.0), ("C", 1.748, 0.0, 0.0)]
    entry = _bench_entry("B1", [(1, "C", 0), (2, "C", 0)],
                         [(1, 2, "formed")], smiles=("[C]", "[C]"),
                         forming=[[1, 2]])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree = root / "tree"
        tree.mkdir()
        for side in ("a", "b"):
            _bench_job(tree, f"partners/{side}", "! XTB", atoms[:1])
        _bench_scan(tree, "ec-1", [-75.0] * 7 + [-74.9] + [-75.0] * 8, pair=(0, 1),
                    atoms=atoms)
        _bench_ts(tree, "ec-1/ts", atoms, amplitudes={
            6: [0.4, 0.0, 0.0, 0.4, 0.0, 0.0]})
        far = [("C", 0.0, 0.0, 0.0), ("C", 1.900, 0.0, 0.0)]
        _bench_write_set(tree, "ec-1", entry)
        _bench_opt(tree, "ec-1/ts/RC", far)
        _bench_opt(tree, "ec-1/ts/PC", atoms)
        done = subprocess.run([sys.executable, "-m", "orcamon", "--root", str(tree),
                               "connectivity", "ec-1/ts/PC", "--list", "--json"],
                              capture_output=True, text=True,
                              env={**os.environ, "PYTHONPATH": str(repo / "src"),
                                   "HERDR_ENV": "0"})
        document = _bench_json(done) or {}
        check("orcamon reads the 1.15 contact as a bond and the 1.25 one as none",
              sorted(tuple(sorted(bond["atoms"])) for bond in document.get("current", []))
              == [(0, 1)], f"{(done.stdout + done.stderr)[-300:]}")
        setfile = _bench_set(root, [entry])
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "B1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("the verdict follows orcamon's reading",
              result.get("verdict") == "hit", f"{result}")


def test_the_benchmark_writes_the_record():
    print("\n#261: the record counts the funnel, the stages and the tables from a store")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]

    def entry(entry_id, pair_key, smiles, bonds, forming, scope="in", reason=None):
        atoms = [(1, "C", 0), (2, "O", 0), (3, "H", 0), (4, "H", 1)]
        return _bench_entry(entry_id, atoms, bonds, smiles=smiles, forming=forming,
                            scope=scope, reason=reason)

    entries = [
        entry("A1", "CO.O", ("CO", "O"),
              [(1, 2, "kept"), (2, 3, "formed"), (1, 4, "broken")], [[2, 3]]),
        entry("B1", "C.O", ("C", "O"),
              [(1, 2, "kept"), (1, 3, "formed")], [[1, 3]]),
        entry("C1", "CN.N", ("CN", "N"),
              [(1, 2, "kept"), (1, 3, "formed"), (3, 4, "broken")], [[1, 3]]),
        entry("U1", "C", ("C",), [(1, 2, "kept")], [], scope="out",
              reason="one reactant"),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setfile = _bench_set(root, entries)
        outcomes = root / "outcomes.jsonl"
        lines = [
            {"arm": "procedure", "entry": "A1", "pair_key": "CO.O",
             "reacting_pair": [1, 3], "tree": str(root / "a"), "verdict": "hit",
             "stage": "hit", "ts": "ec-1/ts", "wall_s": 12.54},
            {"arm": "procedure", "entry": "B1", "pair_key": "C.O",
             "reacting_pair": [0, 2], "tree": str(root / "b"),
             "verdict": "gate failed", "stage": "gate failed", "ts": None,
             "wall_s": 8.0},
            {"arm": "procedure", "entry": "C1", "pair_key": "CN.N",
             "reacting_pair": [1, 4], "tree": str(root / "c"),
             "verdict": "another reaction", "stage": "another reaction",
             "ts": "ec-1/ts", "wall_s": 30.0, "sibling": "C2",
             "other_changes": [{"ts": "ec-1/ts", "formed": [["C", "H"]],
                                "broken": [["H", "H"]]}]},
        ]
        outcomes.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
        out = root / "out"
        done = _bench_cli(repo, "--benchmark", "--record", "--outcomes", str(outcomes),
                          "--set", str(setfile), "--out", str(out))
        check("the record mode exits 0 and writes both files",
              done.returncode == 0 and (out / "record.md").is_file()
              and (out / "record.json").is_file(),
              (done.stdout + done.stderr)[-400:])
        record = _bench_json_file(out / "record.json")
        funnel = record["arms"]["procedure"]["funnel"]
        check("the funnel is per entry: 3 in scope, 3 built, 0 with a stable "
              "Target complex, 2 with a passing TS, 1 hit",
              funnel == {"in scope": 3, "built": 3, "a stable Target complex": 0,
                         "a passing TS": 2, "the reference's products": 1,
                         "hit": 1, "the level's answer": 1}, f"{funnel}")
        counts = record["arms"]["procedure"]["stages"]
        check("the stages count one of each and the out-of-scope entry",
              counts["hit"] == 1 and counts["another reaction"] == 1
              and counts["gate failed"] == 1 and counts["out of scope"] == 1
              and sum(counts.values()) == 4, f"{counts}")
        rows = {row["pair_key"]: row for row in record["pairs"]}
        check("the pair table has one row per pair with its entries, runs and hits",
              len(rows) == 3 and rows["CO.O"] == {"pair_key": "CO.O", "entries": 1,
                                                 "runs": 1, "hits": 1}
              and rows["C.O"]["hits"] == 0, f"{rows}")
        runs = record["runs"]
        check("the hit's run names its reacting pair and the TS that hit",
              any(run["reacting_pair"] == [1, 3] and run["hit"]
                  and run["hit"]["entry"] == "A1" for run in runs), f"{runs}")
        check("a run's wall time is recorded",
              any(run["wall_s"] == 12.54 for run in runs), f"{runs}")
        check("another reaction is listed with its sibling and element-pair changes",
              record["another_reaction"] and
              record["another_reaction"][0]["formed"] == [["C", "H"]]
              and record["another_reaction"][0]["sibling"] == "C2",
              f"{record['another_reaction']}")
        check("the signature table groups the entries by their bond changes",
              len(record["signatures"]) >= 3
              and sum(row["entries"] for row in record["signatures"]) == 4,
              f"{record['signatures']}")
        text = (out / "record.md").read_text()
        check("the Markdown carries the same funnel and the hit",
              "| hit | 1 |" in text and "CO.O" in text, text[-400:])


def test_the_benchmark_record_counts_the_reference_products():
    print("\n#292: the funnel counts the entries whose passing TS reached the "
          "reference's products, by the reference's mechanism or another, and the "
          "Another reaction table says which reached the same products")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    atoms = [(1, "C", 0), (2, "O", 0), (3, "H", 0), (4, "H", 1)]
    bonds = [(1, 2, "kept"), (1, 3, "formed"), (3, 4, "broken")]
    entries = [_bench_entry(name, atoms, bonds, smiles=("CO", "[H][H]"),
                            forming=[[1, 3]]) for name in ("H1", "S1", "O1")]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setfile = _bench_set(root, entries)
        outcomes = root / "outcomes.jsonl"
        other = [{"ts": "ec-1/ts", "formed": [["H", "O"]], "broken": [["H", "H"]]}]
        lines = [
            {"arm": "procedure", "entry": "H1", "pair_key": "CO.[H][H]",
             "tree": str(root / "h"), "verdict": "hit", "stage": "hit",
             "ts": "ec-1/ts", "product_graph_matches": True},
            # The reference's products by another mechanism, as R30.
            {"arm": "procedure", "entry": "S1", "pair_key": "CO.[H][H]",
             "tree": str(root / "s"), "verdict": "another reaction",
             "stage": "another reaction", "ts": "ec-1/ts",
             "product_graph_matches": True, "other_changes": other},
            {"arm": "procedure", "entry": "O1", "pair_key": "CO.[H][H]",
             "tree": str(root / "o"), "verdict": "another reaction",
             "stage": "another reaction", "ts": "ec-1/ts",
             "product_graph_matches": False, "other_changes": other},
        ]
        outcomes.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
        out = root / "out"
        done = _bench_cli(repo, "--benchmark", "--record", "--outcomes", str(outcomes),
                          "--set", str(setfile), "--out", str(out))
        check("the record is written", done.returncode == 0,
              (done.stdout + done.stderr)[-300:])
        record = _bench_json_file(out / "record.json")
        funnel = record["arms"]["procedure"]["funnel"]
        check("the reference's products count the hit and the same-products entry",
              funnel.get("a passing TS") == 3
              and funnel.get("the reference's products") == 2
              and funnel.get("hit") == 1, f"{funnel}")
        rows = {row["entry"]: row for row in record["another_reaction"]}
        check("the Another reaction table says which reached the same products",
              rows.get("S1", {}).get("same_products") is True
              and rows.get("O1", {}).get("same_products") is False, f"{rows}")
        text = (out / "record.md").read_text()
        places = [text.find(row) for row in ("| a passing TS | 3 |",
                                             "| the reference's products | 2 |",
                                             "| hit | 1 |")]
        check("the Markdown funnel puts the row between a passing TS and hit, and "
              "the table has the column",
              -1 not in places and places == sorted(places)
              and "same products" in text, text[:1200])


def test_the_benchmark_record_counts_the_levels_answer():
    print("\n#297: the funnel counts the level's answer: a hit, barrierless with the "
          "product reached, or no stable product, and never a chain failure")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    atoms = [(1, "C", 0), (2, "O", 0), (3, "H", 0), (4, "H", 1)]
    bonds = [(1, 2, "kept"), (1, 3, "formed"), (3, 4, "broken")]
    stages = {"H1": "hit", "B1": "barrierless, product reached",
              "N1": "no stable product", "Z1": "no barrier", "G1": "gate failed",
              "A1": "another reaction", "J1": "job failed"}
    entries = [_bench_entry(name, atoms, bonds, smiles=("CO", "[H][H]"),
                            forming=[[1, 3]]) for name in stages]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setfile = _bench_set(root, entries)
        outcomes = root / "outcomes.jsonl"
        lines = []
        for name, stage in stages.items():
            line = {"arm": "procedure", "entry": name, "pair_key": "CO.[H][H]",
                    "tree": str(root / name), "verdict": stage, "stage": stage}
            if stage == "job failed":
                # A run whose job failed after one EC was barrierless is not
                # answered: its other ECs never ended.
                line.update(job="ec-2/opt", reached="barrierless, product reached")
            lines.append(line)
        outcomes.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
        out = root / "out"
        done = _bench_cli(repo, "--benchmark", "--record", "--outcomes", str(outcomes),
                          "--set", str(setfile), "--out", str(out))
        check("the record is written", done.returncode == 0,
              (done.stdout + done.stderr)[-300:])
        funnel = _bench_json_file(out / "record.json")["arms"]["procedure"]["funnel"]
        check("the level's answer counts the hit, the barrierless entry and the one "
              "with no stable product", funnel.get("the level's answer") == 3
              and funnel.get("hit") == 1, f"{funnel}")
        text = (out / "record.md").read_text()
        check("the Markdown funnel ends with the row and says what it means",
              "| hit | 1 |\n| the level's answer | 3 |" in text
              and "every other stage is a chain failure" in text, text[:1500])


def test_the_benchmark_record_accounts_for_the_set():
    print("\n#261: with the committed set and an empty store, all 86 entries are accounted for")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out"
        empty = Path(tmp) / "empty.jsonl"
        done = _bench_cli(repo, "--benchmark", "--record", "--outcomes", str(empty),
                          "--out", str(out))
        check("the record is written from an empty store", done.returncode == 0
              and (out / "record.md").is_file(), (done.stdout + done.stderr)[-300:])
        record = _bench_json_file(out / "record.json")
        counts = record["arms"]["procedure"]["stages"]
        check("the stages account for all 86 entries, 27 of them out of scope",
              sum(counts.values()) == 86 and counts["out of scope"] == 27,
              f"{counts}")
        check("the 27 unimolecular entries are listed with their reason",
              len(record["out_of_scope"]) == 27
              and {row["reason"] for row in record["out_of_scope"]} == {"one reactant"},
              f"{record['out_of_scope'][:2]}")
        check("the pair table has 14 rows",
              len(record["pairs"]) == 14, f"{len(record['pairs'])}")
        check("the procedure funnel starts at 59 in scope",
              record["arms"]["procedure"]["funnel"]["in scope"] == 59,
              f"{record['arms']['procedure']['funnel']}")


def test_the_benchmark_record_counts_the_new_stages():
    print("\n#279: the stage table counts every new stage and still sums to the "
          "set's 86 entries")
    import json
    import sys
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import listing, scorer

    document = listing.load_set()
    in_scope = [entry for entry in document["entries"]
                if entry["scope"] == listing.IN_SCOPE]
    stages = list(scorer.STAGES)
    expected = {name: 0 for name in stages}
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        outcomes = base / "outcomes.jsonl"
        lines = []
        for number, entry in enumerate(in_scope):
            stage = stages[number % len(stages)]
            expected[stage] += 1
            lines.append({"arm": "procedure", "entry": entry["id"],
                          "pair_key": entry["pair_key"], "reacting_pair": [0, 1],
                          "tree": str(base / f"run-{number}"), "verdict": stage,
                          "stage": stage, "wall_s": 1.0})
        outcomes.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
        out = base / "out"
        done = _bench_cli(repo, "--benchmark", "--record", "--outcomes",
                          str(outcomes), "--out", str(out))
        check("the record is written", done.returncode == 0,
              (done.stdout + done.stderr)[-300:])
        data = json.loads((out / "record.json").read_text())
        counts = data["arms"]["procedure"]["stages"]
        check("every new stage has its own row",
              set(stages) <= set(counts), f"{sorted(set(stages) - set(counts))}")
        check("each stage's count is the synthetic store's",
              all(counts[name] == count for name, count in expected.items()),
              f"{counts} vs {expected}")
        check("the stage table still accounts for all 86 entries, 27 out of scope",
              sum(counts.values()) == 86 and counts["out of scope"] == 27, f"{counts}")
        text = (out / "record.md").read_text()
        check("the record's prose does not call a barrierless verdict a miss",
              "`barrierless, product reached` or `no stable product`. A reaction "
              "that has no barrier" in text and "is answered, not missed" in text,
              text[-800:])


def test_the_benchmark_record_funnel_counts_a_stable_target():
    print("\n#279: the funnel's 'a stable Target complex' counts the entries whose "
          "Target matched, and a barrierless verdict is a stage, not a hit")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        entries = [
            _bench_entry("T1", _BENCH_ATOMS, _BENCH_BONDS, smiles=("CO", "[H][H]"),
                         forming=[[1, 5]]),
            _bench_entry("T2", _BENCH_ATOMS, _BENCH_BONDS, smiles=("CO", "[H][H]"),
                         forming=[[1, 5]]),
            _bench_entry("T3", _BENCH_ATOMS, _BENCH_BONDS, smiles=("CO", "[H][H]"),
                         forming=[[1, 5]]),
        ]
        setfile = _bench_set(base, entries)
        outcomes = base / "outcomes.jsonl"
        lines = [
            {"arm": "procedure", "entry": "T1", "pair_key": "CO.[H][H]",
             "reacting_pair": [0, 4], "tree": str(base / "t1"), "verdict": "hit",
             "stage": "hit", "target": True, "wall_s": 1.0},
            {"arm": "procedure", "entry": "T2", "pair_key": "CO.[H][H]",
             "reacting_pair": [0, 4], "tree": str(base / "t2"),
             "verdict": "barrierless, product reached",
             "stage": "barrierless, product reached", "target": None, "wall_s": 1.0},
            {"arm": "procedure", "entry": "T3", "pair_key": "CO.[H][H]",
             "reacting_pair": [0, 4], "tree": str(base / "t3"),
             "verdict": "no stable product", "stage": "no stable product",
             "target": False, "wall_s": 1.0},
        ]
        outcomes.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
        out = base / "out"
        done = _bench_cli(repo, "--benchmark", "--record", "--outcomes",
                          str(outcomes), "--set", str(setfile), "--out", str(out))
        check("the record is written", done.returncode == 0,
              (done.stdout + done.stderr)[-300:])
        data = json.loads((out / "record.json").read_text())
        funnel = data["arms"]["procedure"]["funnel"]
        stages = data["arms"]["procedure"]["stages"]
        check("one entry's Target matched; the null and false ones do not count",
              funnel == {"in scope": 3, "built": 3,
                         "a stable Target complex": 1, "a passing TS": 1,
                         "the reference's products": 1, "hit": 1,
                         "the level's answer": 3}, f"{funnel}")
        check("the barrierless verdict is counted in its own stage row, not as a hit",
              stages["barrierless, product reached"] == 1 and stages["hit"] == 1
              and funnel["hit"] == 1, f"{stages}")


def test_the_benchmark_record_keeps_and_renders_earlier_records():
    print("\n#279: a replaced record moves to records/REVISION and the table shows "
          "it beside the new one")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]

    def old_record(revision, date, funnel, stages):
        return {"header": {"orcamon revision": revision, "date": date},
                "arms": {"procedure": {"funnel": funnel, "stages": stages}}}

    def write_outcomes(path, revision, date):
        path.write_text(json.dumps({"header": {
            "orcamon_revision": revision, "date": date,
            "explore_revision": "abc1234", "orca": "6.1.1", "xtb": "6.7.1",
            "crest": "3.0.2", "driver": "the procedure arm (no model)",
            "cores": 8, "limit_hours": 12.0}}) + "\n")

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        setfile = _bench_set(base, [_bench_entry(
            "T1", _BENCH_ATOMS, _BENCH_BONDS, smiles=("CO", "[H][H]"),
            forming=[[1, 5]])])
        out = base / "out"
        (out / "records" / "aad5591").mkdir(parents=True)
        aad = old_record("aad5591", "2026-10-26",
                         {"in scope": 59, "built": 58, "a coarse barrier": 33,
                          "a passing TS": 29, "hit": 2},
                         {"hit": 2, "no barrier": 25, "another reaction": 6})
        aad_bytes = json.dumps(aad, indent=1).encode()
        (out / "records" / "aad5591" / "record.json").write_bytes(aad_bytes)
        abc = old_record("abc1234", "2026-10-27",
                         {"in scope": 59, "built": 58, "a coarse barrier": 34,
                          "a passing TS": 32, "hit": 9},
                         {"hit": 9, "no barrier": 24, "another reaction": 20})
        abc_bytes = json.dumps(abc, indent=1).encode()
        (out / "record.json").write_bytes(abc_bytes)
        (out / "record.md").write_bytes(b"the record abc1234 wrote\n")
        outcomes = base / "outcomes.jsonl"
        write_outcomes(outcomes, "def5678", "2026-10-28")
        done = _bench_cli(repo, "--benchmark", "--record", "--outcomes",
                          str(outcomes), "--set", str(setfile), "--out", str(out))
        check("the record is written", done.returncode == 0,
              (done.stdout + done.stderr)[-300:])
        check("the record it replaced moved into records/abc1234/ byte for byte",
              (out / "records" / "abc1234" / "record.json").read_bytes() == abc_bytes
              and (out / "records" / "abc1234" / "record.md").read_bytes()
              == b"the record abc1234 wrote\n", "moved file differs")
        check("the older record under records/ is untouched",
              (out / "records" / "aad5591" / "record.json").read_bytes() == aad_bytes,
              "aad5591 changed")
        text = (out / "record.md").read_text()
        section = text.split("## Earlier records", 1)[1].split("\n## ", 1)[0]
        header = next(line for line in section.splitlines() if line.startswith("|"))
        check("the table has this record then abc1234 then aad5591",
              header == "| row | this record | abc1234 | aad5591 |", header)
        row = next(line for line in section.splitlines()
                   if line.startswith("| no barrier |"))
        check("a row an old record has and the new one lacks shows an em dash",
              row == "| no barrier | 0 | 24 | 25 |", row)
        old_row = next(line for line in section.splitlines()
                       if line.startswith("| a coarse barrier |"))
        check("an old row the new record lacks shows an em dash for it",
              old_row == "| a coarse barrier | \u2014 | 34 | 33 |", old_row)
        write_outcomes(outcomes, "def5678", "2026-10-28")
        done = _bench_cli(repo, "--benchmark", "--record", "--outcomes",
                          str(outcomes), "--set", str(setfile), "--out", str(out))
        check("a second write of the same revision moves nothing",
              done.returncode == 0
              and not (out / "records" / "def5678").exists()
              and sorted(path.name for path in (out / "records").iterdir())
              == ["aad5591", "abc1234"],
              f"{sorted(path.name for path in (out / 'records').iterdir())}")


def test_the_benchmark_record_shows_0ab3690_before_aad5591():
    print("\n#279: the earlier-records table renders the repository's own two records "
          "in commit order")
    import json
    import shutil
    import sys
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import listing, record

    folder = repo / "docs" / "skill-evals" / "benchmark"
    zero = folder / "records" / "0ab3690" / "record.json"
    source = zero if zero.is_file() else folder / "record.json"
    document = json.loads(source.read_text())
    check("the 0ab3690 record was found, top-level or under records/",
          (document.get("header") or {}).get("orcamon revision") == "0ab3690",
          f"{source} {(document.get('header') or {}).get('orcamon revision')}")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out"
        (out / "records" / "0ab3690").mkdir(parents=True)
        (out / "records" / "aad5591").mkdir(parents=True)
        shutil.copy(source, out / "records" / "0ab3690" / "record.json")
        shutil.copy(folder / "records" / "aad5591" / "record.json",
                    out / "records" / "aad5591" / "record.json")
        current = record.build(listing.load_set(), [], {})
        headers, rows = record.earlier_table(current, record.earlier_records(out))
        check("0ab3690's column comes before aad5591's, the same date and a later "
              "commit", headers == ["row", "this record", "0ab3690", "aad5591"],
              f"{headers}")
        table = {row[0]: row for row in rows}
        check("hit is 0 here, 9 from 0ab3690 and 2 from aad5591",
              table["hit"][1:] == [0, 9, 2], f"{table.get('hit')}")
        check("no barrier is 0 here, 24 and 25",
              table["no barrier"][1:] == [0, 24, 25], f"{table.get('no barrier')}")
        check("another reaction is 0 here, 20 and 6",
              table["another reaction"][1:] == [0, 20, 6],
              f"{table.get('another reaction')}")


def test_the_benchmark_solution_record_has_its_own_folder():
    print("\n#283: a solution-set record writes benchmark/solution/ and leaves the "
          "headline record and its earlier records alone")
    import json
    import shutil
    import subprocess
    import sys
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        evals = base / "skill-evals"
        shutil.copytree(repo / "docs" / "skill-evals", evals,
                        ignore=shutil.ignore_patterns("__pycache__"))
        benchmark = evals / "benchmark"
        entry = _bench_entry("S1", _BENCH_ATOMS, _BENCH_BONDS,
                             smiles=("CO", "[H][H]"), forming=[[1, 5]])
        entry["solvent"] = "water"
        entry["barrierless"] = False
        (benchmark / "solution.json").write_text(json.dumps({
            "notice": "MIT License",
            "source": {"commit": "ours", "citations": []},
            "entries": [entry]}))
        headline = benchmark / "record.md"
        headline.write_text("the headline record\n")
        headline_json = benchmark / "record.json"
        headline_json.write_text(json.dumps({"header": {"orcamon revision": "aad5591"}}))
        records = benchmark / "records"
        records_before = sorted(str(path.relative_to(records))
                                for path in records.rglob("*"))
        outcomes = base / "outcomes.jsonl"
        outcomes.write_text(
            json.dumps({"header": {"orcamon revision": "deadbee"}}) + "\n"
            + json.dumps({"arm": "procedure", "entry": "S1",
                          "pair_key": "CO.[H][H]", "reacting_pair": [0, 4],
                          "tree": str(base / "t"), "verdict": "hit",
                          "stage": "hit", "target": True, "wall_s": 1.0}) + "\n")

        def run(*argv):
            return subprocess.run([sys.executable, str(evals / "run.py"),
                                   "--benchmark", *argv],
                                  capture_output=True, text=True, timeout=300)

        solution_set = str(benchmark / "solution.json")
        done = run("--record", "--outcomes", str(outcomes), "--set", solution_set)
        check("a solution run's record goes to benchmark/solution/",
              done.returncode == 0
              and (benchmark / "solution" / "record.md").is_file()
              and (benchmark / "solution" / "record.json").is_file(),
              (done.stdout + done.stderr)[-300:])
        check("and the headline record and its earlier records are untouched",
              headline.read_text() == "the headline record\n"
              and headline_json.read_text()
              == json.dumps({"header": {"orcamon revision": "aad5591"}})
              and sorted(str(path.relative_to(records))
                         for path in records.rglob("*")) == records_before,
              f"{sorted(str(path.relative_to(records)) for path in records.rglob('*'))}")

        reactions = json.loads((benchmark / "reactions.json").read_text())
        first = next(item for item in reactions["entries"] if item["scope"] == "in")
        reactions_store = base / "reactions.jsonl"
        reactions_store.write_text(
            json.dumps({"header": {"orcamon revision": "deadbee"}}) + "\n"
            + json.dumps({"arm": "procedure", "entry": first["id"],
                          "pair_key": first["pair_key"], "reacting_pair": [0, 1],
                          "tree": str(base / "r"), "verdict": "hit",
                          "stage": "hit", "wall_s": 1.0}) + "\n")
        done = run("--record", "--outcomes", str(reactions_store),
                   "--set", str(benchmark / "reactions.json"))
        check("reactions.json named by its own path still writes benchmark/, and "
              "makes no benchmark/reactions/",
              done.returncode == 0
              and (benchmark / "record.md").read_text() != "the headline record\n"
              and not (benchmark / "reactions").exists(),
              (done.stdout + done.stderr)[-300:])

        before = (benchmark / "solution" / "record.md").read_bytes()
        explicit = base / "explicit"
        done = run("--record", "--outcomes", str(outcomes), "--set", solution_set,
                   "--out", str(explicit))
        check("an explicit --out wins for the solution set and leaves its default "
              "folder alone",
              done.returncode == 0 and (explicit / "record.md").is_file()
              and (benchmark / "solution" / "record.md").read_bytes() == before,
              (done.stdout + done.stderr)[-300:])

        readme = (repo / "docs" / "skill-evals" / "README.md").read_text()
        check("the README says where each set's record goes",
              "benchmark/solution/" in readme and "reactions.json" in readme
              and "set file's stem" in readme,
              f"{'benchmark/solution/' in readme}")

        reactions_before = (benchmark / "record.md").read_bytes()
        explicit_reactions = base / "explicit-reactions"
        done = run("--record", "--outcomes", str(reactions_store),
                   "--set", str(benchmark / "reactions.json"),
                   "--out", str(explicit_reactions))
        check("an explicit --out also wins for reactions.json",
              done.returncode == 0
              and (explicit_reactions / "record.md").is_file()
              and (benchmark / "record.md").read_bytes() == reactions_before,
              (done.stdout + done.stderr)[-300:])


def test_the_benchmark_record_names_its_header_and_terms():
    print("\n#261: the header names every reproduction fact and the terms say who was "
          "given what")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out"
        _bench_cli(repo, "--benchmark", "--record", "--outcomes",
                   str(Path(tmp) / "none.jsonl"), "--out", str(out))
        text = (out / "record.md").read_text()
        fields = ("date", "orcamon revision", "explore.md revision", "the set's commit",
                  "ORCA", "xtb", "CREST", "driver and model", "cores",
                  "wall-clock limit per run", "solvent")
        missing = [field for field in fields if f"- {field}:" not in text]
        check("the header names every field", not missing, f"{missing}")
        check("and a line run without --development has no line row",
              "- line:" not in text, text[:600])
        check("the header carries the set's commit and the explore.md revision",
              "c1ba9cdd124f1fc4bbef4fee8cdd410e5703cfdc" in text, text[:600])
        check("the terms quote 95%, the citation and that no TS-tools run was made",
              "95%" in text and "J. Comput. Chem. 2024" in text
              and "No TS-tools run was made here" in text, text[-600:])


def test_the_benchmark_record_holds_no_orca_data():
    print("\n#261: the record holds no energy, coordinate or frequency value from the tree")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree, entry = _bench_plain_tree(root)
        setfile = _bench_set(root, [entry])
        # The tree's outputs carry these values; the record must not.
        (tree / "ec-1/ts/RC" / "job.out").write_text(
            (tree / "ec-1/ts/RC" / "job.out").read_text()
            + "\n# -123.456789 energy, -987.65 frequency, 4.32109 coordinate\n")
        outcomes = root / "outcomes.jsonl"
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree), "--entry",
                          "T1", "--set", str(setfile), "--outcomes", str(outcomes))
        check("the tree is scored into the store", done.returncode == 0
              and outcomes.is_file(), (done.stdout + done.stderr)[-300:])
        out = root / "out"
        done = _bench_cli(repo, "--benchmark", "--record", "--outcomes", str(outcomes),
                          "--set", str(setfile), "--out", str(out))
        check("the record is written", done.returncode == 0, done.stderr[-300:])
        texts = [(out / "record.md").read_text(), (out / "record.json").read_text()]
        check("no distinctive value from the tree appears in the record",
              all(value not in text for text in texts
                  for value in ("-123.456789", "-987.65", "4.32109")),
              f"{[value for value in ('-123.456789', '-987.65', '4.32109') if value in texts[0]]}")
        import re
        long_decimals = [match for text in texts
                         for match in re.findall(r"\d+\.\d{6,}", text)]
        check("the record holds no number with six or more decimals",
              not long_decimals, f"{long_decimals[:4]}")

        # The solution-phase record is covered by the same invariant: its
        # header, funnel and stages hold counts, names and the solvent only.
        solution = root / "solution"
        solution.mkdir()
        solution_entry = _bench_entry("T1", _BENCH_ATOMS, _BENCH_BONDS,
                                      smiles=("CO", "[H][H]"), forming=[[1, 5]])
        solution_entry["solvent"] = "water"
        solution_entry["barrierless"] = False
        solution_set = _bench_set(solution, [solution_entry])
        solution_outcomes = solution / "outcomes.jsonl"
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(solution_set),
                          "--outcomes", str(solution_outcomes))
        check("the solution tree is scored into its own store",
              done.returncode == 0 and solution_outcomes.is_file(),
              (done.stdout + done.stderr)[-300:])
        done = _bench_cli(repo, "--benchmark", "--record", "--outcomes",
                          str(solution_outcomes), "--set", str(solution_set),
                          "--out", str(solution / "out"))
        check("the solution record is written", done.returncode == 0,
              done.stderr[-300:])
        solution_texts = [(solution / "out" / "record.md").read_text(),
                          (solution / "out" / "record.json").read_text()]
        solution_decimals = [match for text in solution_texts
                             for match in re.findall(r"\d+\.\d{6,}", text)]
        check("the solution record holds counts and stage names only",
              all(value not in text for text in solution_texts
                  for value in ("-123.456789", "-987.65", "4.32109"))
              and not solution_decimals, f"{solution_decimals[:4]}")


def test_the_benchmark_record_shows_the_gap_between_the_arms():
    print("\n#261: the gap is per reactant pair when both arms are in the store")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    atoms = [(1, "C", 0), (2, "O", 0), (3, "H", 0), (4, "H", 1)]
    entries = [
        _bench_entry("A1", atoms, [(1, 2, "kept"), (2, 3, "formed")],
                     smiles=("CO", "O"), forming=[[2, 3]]),
        _bench_entry("A2", atoms, [(1, 2, "kept"), (1, 3, "formed")],
                     smiles=("CO", "O"), forming=[[1, 3]]),
        _bench_entry("A3", atoms, [(1, 2, "kept"), (2, 4, "formed")],
                     smiles=("CO", "O"), forming=[[2, 4]]),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setfile = _bench_set(root, entries)
        outcomes = root / "outcomes.jsonl"
        lines = [
            {"entry": "A1", "pair_key": "CO.O", "verdict": "hit", "stage": "hit",
             "reacting_pair": [1, 3], "tree": str(root / "a"), "wall_s": 5.0},
            {"entry": "A2", "pair_key": "CO.O", "verdict": "hit", "stage": "hit",
             "reacting_pair": [1, 3], "tree": str(root / "a"), "wall_s": 5.0},
            {"entry": "A3", "pair_key": "CO.O", "verdict": "gate failed",
             "stage": "gate failed", "reacting_pair": [1, 3], "tree": str(root / "a"),
             "wall_s": 5.0},
            {"arm": "agent", "pair_key": "CO.O", "verdict": "hit", "stage": "hit",
             "reached": ["A1"], "of": 3, "tree": str(root / "agent"), "wall_s": 60.0,
             "questions": [{"question": "go?", "answer": "yes"}]},
        ]
        outcomes.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
        out = root / "out"
        _bench_cli(repo, "--benchmark", "--record", "--outcomes", str(outcomes),
                   "--set", str(setfile), "--out", str(out))
        record = _bench_json_file(out / "record.json")
        check("the gap row says 2 against 1",
              record["gap"] and record["gap"][0]["procedure_hits"] == 2
              and record["gap"][0]["agent_reached"] == 1, f"{record['gap']}")
        text = (out / "record.md").read_text()
        check("the Markdown shows the gap", "| CO.O | 2 | 1 |" in text, text[-400:])

        # Only one arm: no gap rows, and the record says the other arm was not run.
        outcomes.write_text("\n".join(json.dumps(line) for line in lines[:3]) + "\n")
        _bench_cli(repo, "--benchmark", "--record", "--outcomes", str(outcomes),
                   "--set", str(setfile), "--out", str(out))
        record = _bench_json_file(out / "record.json")
        check("one arm gives no gap rows and says the agent arm was not run",
              record["gap"] == [] and "agent arm was not run" in record["gap_note"],
              f"{record['gap']} {record['gap_note']}")


def _bench_crest(root, name, count):
    """A finished CREST conformer search with `count` conformers, its frames
    each carrying an energy in the comment."""
    from pathlib import Path

    job = Path(root) / name
    job.mkdir(parents=True, exist_ok=True)
    (job / "job.toml").write_text(_BENCH_CREST_TOML)
    (job / "job.xyz").write_text(_bench_xyz([("C", 0.0, 0.0, 0.0),
                                             ("H", 1.09, 0.0, 0.0)]))
    (job / "job.out").write_text(_BENCH_CREST_LOG.replace("COUNT", str(count)))
    (job / "crest_conformers.xyz").write_text("".join(
        _bench_frame([("C", 0.0, 0.0, 0.4 * index),
                      ("H", 1.09, 0.0, 0.4 * index)],
                     f"{-12.50 + 0.01 * index:.8f}")
        for index in range(count)))
    return job


def _bench_irc(root, name, distances):
    """A finished IRC whose full trajectory's ends are the pair distances the
    test writes, so `measure` answers at both listed ends."""
    from pathlib import Path

    job = Path(root) / name
    job.mkdir(parents=True, exist_ok=True)
    (job / "job.inp").write_text(
        "# orcamon draft: ec-1/ts \u00b7 cycle 2\n! XTB IRC\n"
        "%irc MaxIter 20\n  Direction both\nend\n* xyzfile 0 1 start.xyz\n")
    (job / "job.out").write_text(_BENCH_IRC_OUT)
    frames = [_bench_pair_atoms(distance) for distance in distances]
    (job / "start.xyz").write_text(_bench_frame(frames[3], "the TS geometry"))
    (job / "job_IRC_Full_trj.xyz").write_text("".join(
        _bench_frame(atoms, "IRC frame") for atoms in frames))
    (job / "job_IRC_F_trj.xyz").write_text("".join(
        _bench_frame(atoms, "IRC forward") for atoms in frames[3:]))
    (job / "job_IRC_B_trj.xyz").write_text("".join(
        _bench_frame(atoms, "IRC backward") for atoms in frames[:3]))
    return job


def _bench_docker_job(tree, structure=2):
    """A finished one-guest DOCKER job at `ec`, built by the suite's own
    docker job: `energies` names structure 2 as `job.docker.xyz`, and the
    input carries the EC atoms the plan reads."""
    from pathlib import Path

    job = _one_guest_docker_job(Path(tree) / "ec")
    (job / "job.inp").write_text("# EC atoms: 0 5\n" + (job / "job.inp").read_text())
    return job


def _bench_arm(repo, *args, timeout=600, env=None):
    """`run.py --benchmark --arm procedure --dry` and its output."""
    import subprocess
    import sys

    return subprocess.run(
        [sys.executable, str(repo / "docs" / "skill-evals" / "run.py"),
         "--benchmark", "--arm", "procedure", "--dry", *args],
        capture_output=True, text=True, timeout=timeout, env=env)


def _bench_runs(text):
    """[(the run's header line, [the entries it serves])] of a dry listing."""
    runs = []
    for line in text.splitlines():
        if line.startswith("# run "):
            runs.append([line, []])
        elif line.startswith("#   serves ") and runs:
            runs[-1][1] = line.split()[2:]
    return runs


def _bench_plan_line(text, prefix):
    """The first printed line starting with `prefix`: the plan's own lines are
    printed one per step, so a test names the step it is about."""
    return next((line for line in text.splitlines() if line.startswith(prefix)), "")


def _bench_geometry(path):
    from pathlib import Path

    lines = Path(path).read_text().splitlines()
    count = int(lines[0])
    return [(line.split()[0], float(line.split()[1]), float(line.split()[2]),
             float(line.split()[3])) for line in lines[2:2 + count]]


def _bench_nearest(atoms, index):
    import math

    best = None
    for other, (element, x, y, z) in enumerate(atoms):
        if other == index:
            continue
        distance = math.dist(atoms[index][1:], (x, y, z))
        if best is None or distance < best[0]:
            best = (distance, other, element)
    return best


def test_the_benchmark_set_carries_every_mapped_reaction():
    print("\n#276: every entry keeps its mapped reaction, and the converter "
          "gives back every other key exactly")
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import convert, listing

    entries = listing.load_set()["entries"]
    check("every entry has a mapped reaction",
          all(entry.get("mapped") for entry in entries),
          [entry["id"] for entry in entries if not entry.get("mapped")])
    mismatched = [entry["id"] for entry in entries
                  if convert.convert_reaction(entry["id"], entry["mapped"])
                  != {key: value for key, value in entry.items()
                      if key != "mapped"}]
    check("the converter reproduces every entry's other keys exactly",
          not mismatched, f"{mismatched[:6]} of {len(entries)}")
    check("an entry's mapped reaction is the line TS-tools wrote",
          entries[0]["mapped"] == "[N+:1](=[B-:2](/[H:6])[H:7])(\\[H:8])[H:9]."
                                  "[N+:3](=[B-:4](/[H:11])[H:12])(\\[H:5])[H:10]>>"
                                  "[N+:1]([B-:2]([H:6])([H:7])[H:12])"
                                  "([B:4]([N:3]([H:5])[H:10])[H:11])([H:8])[H:9]",
          entries[0]["mapped"])


def _bench_sibling_entry(entry_id, forming):
    """An entry of the plain pair whose reference CGR forms `forming`, its
    other bonds the plain tree's kept ones."""
    bonds = [(1, 2, "kept"), (1, 3, "kept"), (2, 4, "kept")]
    bonds += [(one, other, "formed") for one, other in forming]
    return _bench_entry(entry_id, _BENCH_ATOMS, bonds,
                        smiles=("CO", "[H][H]"), forming=forming)


def test_the_benchmark_scores_a_sibling_reaction():
    print("\n#276: a run is scored only for its planned entries, and a TS that "
          "does a sibling's reaction names it")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        first = _bench_sibling_entry("A", [[1, 5]])       # C0-H4 forms
        second = _bench_sibling_entry("B", [[2, 5]])      # O1-H4 forms
        setfile = _bench_set(base, [first, second])

        def score(entry, tree):
            done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                              "--entry", entry, "--set", str(setfile), "--json")
            document = _bench_json(done) or {}
            return (document.get("entries") or [{}])[0]

        (base / "b").mkdir()
        (base / "c").mkdir()
        # A tree whose TS does B's reaction: H4 ends on the oxygen.
        sibling_tree, _entry = _bench_plain_tree(base / "b")
        _bench_opt(sibling_tree, "ec-1/ts/PC",
                   _BENCH_RC[:4] + [("H", 1.30, -1.09, 0.0)])
        result = score("A", sibling_tree)
        check("A's run, whose TS does B's reaction, is another reaction naming B",
              result.get("verdict") == "another reaction"
              and result.get("sibling") == "B", f"{result}")
        result = score("B", sibling_tree)
        check("the same TS scored for B's own run is a hit",
              result.get("verdict") == "hit", f"{result}")

        # A tree that does neither: H4 starts on the oxygen and ends on the
        # carbon, so the CGR both breaks O1-H4 and forms C0-H4.
        neither_tree, _entry = _bench_plain_tree(base / "c")
        _bench_opt(neither_tree, "ec-1/ts/RC",
                   _BENCH_RC[:4] + [("H", 1.30, -1.09, 0.0)])
        result = score("A", neither_tree)
        check("a TS that matches no entry of the pair names no sibling",
              result.get("verdict") == "another reaction"
              and result.get("sibling") is None, f"{result}")


def test_the_benchmark_arm_lists_its_runs():
    print("\n#276: --dry plans one run per entry, sharing a run only for "
          "isomorphic reference CGRs")
    import collections
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    done = _bench_arm(repo)
    check("the dry mode exits 0", done.returncode == 0,
          (done.stdout + done.stderr)[-500:])
    runs = _bench_runs(done.stdout)
    check("the set's 59 in-scope entries make 56 runs",
          len(runs) == 56, f"{len(runs)}: {[run[1] for run in runs][:4]}")
    shared = sorted(tuple(entries) for _header, entries in runs if len(entries) > 1)
    check("exactly R80 R81, R83 R87 and R92 R93 share a run",
          shared == [("R80", "R81"), ("R83", "R87"), ("R92", "R93")],
          f"{shared}")
    check("the header counts the runs",
          done.stdout.splitlines()[:1] == ["# 56 runs"],
          done.stdout.splitlines()[:1])
    served = collections.Counter(entry for _header, entries in runs for entry in entries)
    from benchmark import listing
    document = listing.load_set()
    in_scope = {entry["id"] for entry in document["entries"]
                if entry["scope"] == listing.IN_SCOPE}
    check("every in-scope entry is served by exactly one run",
          set(served) == in_scope and set(served.values()) == {1},
          f"{sorted(in_scope - set(served))} {sorted(set(served) - in_scope)} "
          f"{collections.Counter(served.values())}")
    check("no entry fails to build",
          not any("built failed" in line for line in done.stdout.splitlines()),
          f"{[line for line in done.stdout.splitlines() if 'built failed' in line][:2]}")


def test_the_benchmark_arm_builds_r69_as_the_singlet():
    print("\n#262, #284: --dry --entries R69 builds the singlet silylene with --mult 1 "
          "and prints its chain")
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    done = _bench_arm(repo, "--entries", "R69", "--peak-guess")
    lines = done.stdout.splitlines()
    check("the run is the only one and names R69's pair",
          done.returncode == 0 and "# 1 runs over 2 forming bonds" in lines
          and "# run 1: [SiH2] + [H][H]" in lines, f"{lines[:4]}")
    check("it serves the entry and builds no failure",
          "#   serves R69" in lines
          and not any("built failed" in line for line in lines), f"{lines[:6]}")
    check("the chain goes on to the docking",
          any(line.startswith("orcamon dock ") for line in lines), f"{lines[:12]}")


def test_the_benchmark_arm_maps_the_pair_through_symmetry():
    print("\n#262: a forming bond to one of two equivalent hydrogens names a "
          "hydrogen on the right atom")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _bench_pair_entry("S1", _BENCH_METHANE, _BENCH_HYDROGEN,
                                  [[2, 6]], ("C", "[H][H]"))
        setfile, tree = _bench_set(root, [entry]), root / "tree"
        tree.mkdir()
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S1",
                          "--set", str(setfile))
        dock = _bench_plan_line(done.stdout, "orcamon dock")
        check("the plan prints the dock line", dock != "",
              (done.stdout + done.stderr)[-400:])
        host, guest = int(_bench_option(dock, "--host-atom")), \
            int(_bench_option(dock, "--guest-atom"))
        a = _bench_geometry(tree / "partners" / "A" / "job.xyz")
        b = _bench_geometry(tree / "partners" / "B" / "job.xyz")
        # The guest is the partner with more atoms on a conformer tie, so
        # methane (A) is the guest and hydrogen (B) the host.
        check("GUEST_ATOM is a hydrogen of methane, its neighbour the carbon",
              a[guest][0] == "H" and _bench_nearest(a, guest)[2] == "C",
              f"{guest} {a}")
        check("HOST_ATOM is one of H2's hydrogens, its neighbour the other",
              b[host][0] == "H" and _bench_nearest(b, host)[2] == "H",
              f"{host} {b}")


def test_the_benchmark_arm_reads_bonds_like_connectivity():
    print("\n#262: the arm's bond reading of a geometry equals connectivity's")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    import sys
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import arm as procedure

    # 1.15 and 1.25 times the C-H Cordero sum (0.76 + 0.31 = 1.07 A): a bond
    # and no bond, by orcamon's own rule.
    atoms = [("C", 0.0, 0.0, 0.0),
             ("H", 1.15 * 1.07, 0.0, 0.0),
             ("H", -1.25 * 1.07, 0.0, 0.0)]
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "tree"
        tree.mkdir()
        job = _bench_job(tree, "opt", "! XTB Opt", atoms)
        (job / "job.out").write_text(_bench_out(atoms))
        (job / "job.xyz").write_text(_bench_xyz(atoms))
        code, document, err = _json(["--root", str(tree), "--liveness", "mtime",
                                     "--no-cache", "connectivity", "opt", "--list"])
        current = sorted(tuple(sorted(bond["atoms"]))
                         for bond in (document or {}).get("current", []))
        reading = sorted(tuple(sorted(pair)) for pair in
                         procedure.bond_pairs(procedure.parse_xyz(
                             (job / "job.xyz").read_text())))
        check("connectivity reads the 1.15 contact as a bond and the 1.25 as none",
              code == 0 and current == [(0, 1)], f"{code} {document} {err}")
        check("the arm's reading of the same geometry is connectivity's",
              reading == current, f"{reading} vs {current}")


def test_the_benchmark_arm_plans_the_dock_line():
    print("\n#262: the printed dock line runs and its EC atoms are the arm's")
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE,
                                  [[1, 6]], ("C", "C"))
        setfile, tree = _bench_set(root, [entry]), root / "tree"
        tree.mkdir()
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        dock = _bench_plan_line(done.stdout, "orcamon dock")
        host, guest = int(_bench_option(dock, "--host-atom")), \
            int(_bench_option(dock, "--guest-atom"))
        with _bench_orcamon_on_path(repo, tree) as env:
            ran = subprocess.run(dock, shell=True, cwd=tree, env=env,
                                 capture_output=True, text=True, timeout=120)
        text = (tree / "ec" / "job.inp").read_text() if (tree / "ec" / "job.inp").is_file() else ""
        check("the dock line runs as printed and prints EC atoms",
              ran.returncode == 0 and "EC atoms" in ran.stdout + ran.stderr,
              f"{ran.returncode} {ran.stdout} {ran.stderr}")
        check("EC_I is the host atom and EC_J is host count + guest atom",
              f"# EC atoms: {host} {5 + guest}" in text
              and f"EC atoms   {host} {5 + guest}" in ran.stdout + ran.stderr,
              f"{host} {guest}: {text} / {ran.stdout}")


def test_the_benchmark_arm_takes_guest_points():
    print("\n#262: a flexible guest's conformers give its guest points and ECs")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _bench_pair_entry("S3", _BENCH_METHANE, _BENCH_BUTANE,
                                  [[1, 6]], ("C", "CCCC"))
        setfile = _bench_set(root, [entry])
        for conformers, points, chains in ((5, "1,2,3", 3), (2, "1,2", 2)):
            tree = root / f"tree-{conformers}"
            tree.mkdir()
            _bench_crest(tree, "crest/B", conformers)
            done = _bench_arm(repo, "--tree", str(tree), "--entries", "S3",
                              "--set", str(setfile), "--cores", "24")
            dock = _bench_plan_line(done.stdout, "orcamon dock")
            derives = [line for line in done.stdout.splitlines()
                       if line.startswith("orcamon derive ec --point")]
            check(f"{conformers} conformers dock the lowest three as {points}",
                  _bench_option(dock, "--guest-points") == points,
                  f"{dock} / {(done.stdout + done.stderr)[-300:]}")
            check(f"{conformers} conformers give ECs 1 to {chains}",
                  len(derives) == chains
                  and [i for i in range(1, chains + 1)
                       if f"derive ec --point {i} " not in " ".join(derives)] == [],
                  f"{derives[:4]}")
        tree = root / "tree-rigid"
        tree.mkdir()
        _bench_docker_job(tree)
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(_bench_set(root, [
                              _bench_pair_entry("S2", _BENCH_METHANE,
                                                _BENCH_METHANE, [[1, 6]],
                                                ("C", "C"))])), "--cores", "24")
        dock = _bench_plan_line(done.stdout, "orcamon dock")
        opt = _bench_plan_line(done.stdout, "orcamon derive ec --point")
        derives = [line for line in done.stdout.splitlines()
                   if line.startswith("orcamon derive ec --point")]
        check("a rigid guest takes no --guest-points and one EC",
              dock == "" and len(derives) == 1, f"{dock} {derives}")
        check("its one EC is the pose energies names as job.docker.xyz",
              _bench_option(opt, "--point") == "1", opt)


def test_the_benchmark_arm_skips_a_guest_with_no_docked_pose():
    print("\n#297: a guest DOCKER kept no pose for is no EC, and the others go on")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _bench_pair_entry("S3", _BENCH_METHANE, _BENCH_BUTANE,
                                  [[1, 6]], ("C", "CCCC"))
        setfile = _bench_set(root, [entry])
        tree = root / "tree"
        tree.mkdir()
        _bench_crest(tree, "crest/B", 5)
        # Three guests docked, the second's pose file lost: the docking job's
        # energies list guests 1 and 3 only.
        job = _multi_guest_docker_job(tree / "ec", complete=(1, 3))
        (job / "job.docker.struc2.all.optimized.xyz").unlink()
        (job / "job.inp").write_text("# EC atoms: 0 5\n" + (job / "job.inp").read_text())
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S3",
                          "--set", str(setfile), "--cores", "8")
        derives = [line for line in done.stdout.splitlines()
                   if line.startswith("orcamon derive ec --point")]
        check("the chains start from guests 1 and 3, into ec-1 and ec-3",
              [(_bench_option(line, "--point"), _bench_option(line, "--draft"))
               for line in derives] == [("3", "ec-1/opt"), ("1", "ec-3/opt")],
              f"{derives} / {(done.stdout + done.stderr)[-400:]}")
        check("and the cores are divided between the two chains that run",
              all("PAL4" in line for line in derives), f"{derives}")


def test_the_benchmark_arm_redoes_a_push_step_that_leaves_the_set():
    print("\n#284: a push step that forms or breaks a bond outside the set is moved "
          "aside and redone with those pairs held where S has them, and every "
          "later step holds them too")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE,
                                  [[1, 6]], ("C", "C"))
        setfile = _bench_set(root, [entry])
        tree = root / "tree"
        tree.mkdir()
        _bench_chain_ready(tree, entry, aligned=2.00)
        _bench_opt(tree, "ec-1/push/s1", _bench_pair_atoms(1.90))
        _bench_opt(tree, "ec-1/push/s2", _bench_pair_atoms(1.80))
        # In s3, B's H8 has left its carbon (5) for A's H1: H1-H8 forms and
        # C5-H8 breaks, neither a bond of the set (C0-C5).
        strayed = _bench_pair_atoms(1.70)
        strayed[8] = ("H", 0.30, 1.09, 0.0)
        _bench_opt(tree, "ec-1/push/s3", strayed)
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        lines = done.stdout.splitlines()
        check("the strayed step is moved aside",
              "mv ec-1/push/s3 ec-1/push/s3-unheld-1" in lines, done.stdout[-600:])
        redo = _bench_plan_line(done.stdout, "orcamon derive ec-1/push/s2 ")
        check("and redone from s2 with both pairs held",
              "--push 3/6" in redo and "--push-hold 1 8" in redo
              and "--push-hold 5 8" in redo and "--draft ec-1/push/s3" in redo, redo)

        (tree / "ec-1" / "push" / "s3").rename(tree / "ec-1" / "push" / "s3-unheld-1")
        held = _bench_job(tree, "ec-1/push/s3",
                          "! XTB Opt\n%geom\n  Constraints\n    { B 0 5 1.700 C }\n"
                          "    { B 1 8 2.000 C }\n    { B 5 8 1.090 C }\n  end\nend",
                          _bench_pair_atoms(1.70))
        (held / "job.out").write_text(_bench_out(_bench_pair_atoms(1.70)))
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        step = _bench_plan_line(done.stdout, "orcamon derive ec-1/push/s3 ")
        check("the next step carries the holds",
              "--push 4/6" in step and "--push-hold 1 8" in step
              and "--push-hold 5 8" in step, done.stdout[-600:])
        check("and nothing more is moved aside",
              not any(line.startswith("mv ") for line in done.stdout.splitlines()),
              done.stdout[-600:])


def test_the_benchmark_arm_keeps_the_meant_spin_state():
    print("\n#284: a partner whose SMILES reads another spin state is rebuilt with "
          "the entry's --mult, and one of another electron count is not")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    silylene = (["Si", "H", "H"], [(0, 1), (0, 2)])
    methyl = (["C", "H", "H", "H"], [(0, 1), (0, 2), (0, 3)])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # RDKit gives [SiH2] two radical electrons, so `new` writes a triplet;
        # the entry is the singlet. [CH3] is a doublet: an odd count of its
        # own, which no --mult 1 can mean.
        spin = _bench_pair_entry("S2", silylene, _BENCH_HYDROGEN, [[1, 4]],
                                 ("[SiH2]", "[H][H]"))
        (root / "spin").mkdir()
        done = _bench_arm(repo, "--entries", "S2",
                          "--set", str(_bench_set(root / "spin", [spin])),
                          "--peak-guess")
        line = _bench_plan_line(done.stdout, "orcamon new --smiles '[SiH2]'")
        check("the silylene is written with --mult 1",
              _bench_option(line, "--mult") == "1", (done.stdout + done.stderr)[-400:])
        other = _bench_plan_line(done.stdout, "orcamon new --smiles '[H][H]'")
        check("and the partner new already reads as a singlet is written as before",
              other != "" and "--mult" not in other, other)
        radical = _bench_pair_entry("S3", methyl, (["H"], []), [[1, 5]],
                                    ("[CH3]", "[H]"))
        (root / "radical").mkdir()
        done = _bench_arm(repo, "--entries", "S3",
                          "--set", str(_bench_set(root / "radical", [radical])),
                          "--peak-guess")
        check("a doublet partner is not given --mult 1, and is named built failed",
              "--mult" not in done.stdout
              and "S3: built failed: [CH3]: multiplicity 2 (orcamon) vs 1 (set)"
              in done.stdout, (done.stdout + done.stderr)[-400:])


def test_the_benchmark_arm_steps_into_the_aligned_ec():
    print("\n#284: the arm approaches the Aligned EC in six constrained steps from "
          "the optimised EC, the last of them the constrained job")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE,
                                  [[1, 6]], ("C", "C"))
        setfile = _bench_set(root, [entry])
        tree = root / "tree"
        tree.mkdir()
        _bench_ec_job(tree)
        _bench_opt(tree, "ec-1/opt", _bench_pair_atoms(3.70))
        _bench_write_set(tree, "ec-1", entry)
        steps = []
        for step in range(1, 7):
            done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                              "--set", str(setfile))
            steps.append(_bench_plan_line(done.stdout, "orcamon derive ")
                         if " --stage aligned " in done.stdout else "")
            job = (f"ec-1/align/s{step}" if step < 6 else "ec-1/aligned-constrained")
            _bench_opt(tree, job, _bench_pair_atoms(3.70 - step * 0.1))
        for step, line in enumerate(steps, 1):
            previous = "ec-1/opt" if step == 1 else f"ec-1/align/s{step - 1}"
            draft = f"ec-1/align/s{step}" if step < 6 else "ec-1/aligned-constrained"
            check(f"aligned step {step}/6 derives from {previous} into {draft}",
                  line.startswith(f"orcamon derive {previous} --from-set "
                                  "ec-1/set.json --stage aligned ")
                  and _bench_option(line, "--push") == f"{step}/6"
                  and _bench_option(line, "--push-start") == "ec-1/opt"
                  and _bench_option(line, "--draft") == draft, line)
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        free = _bench_plan_line(done.stdout, "orcamon derive ec-1/aligned-constrained "
                                "--like ec-1/opt")
        check("then the free Aligned EC relaxes the last step",
              _bench_option(free, "--draft") == "ec-1/aligned", done.stdout[-400:])


def test_the_benchmark_arm_stops_at_a_matching_aligned_ec():
    print("\n#278: an Aligned EC that already matches the set is barrierless, "
          "product reached, and no Target complex is written")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE,
                                  [[1, 6]], ("C", "C"))
        setfile = _bench_set(root, [entry])
        tree = root / "tree"
        tree.mkdir()
        _bench_ec_job(tree)
        _bench_opt(tree, "ec-1/opt", _bench_pair_atoms(2.00))
        _bench_write_set(tree, "ec-1", entry)
        _bench_opt(tree, "ec-1/aligned-constrained", _bench_pair_atoms(2.00))
        _bench_opt(tree, "ec-1/aligned", _bench_pair_atoms(1.52))
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        check("the matching Aligned EC ends the chain barrierless",
              "# ec-1: barrierless, product reached" in done.stdout,
              f"{(done.stdout + done.stderr)[-400:]}")
        check("no Target complex and no NEB-TS is written",
              "target" not in done.stdout and "--neb-ts" not in done.stdout,
              done.stdout[-400:])


def test_the_benchmark_arm_starts_from_the_constrained_aligned_ec_on_drift():
    print("\n#289: a forming pair past sum + 2.0 A in the Aligned EC makes S the "
          "constrained job for every push step, the changes line and the NEB-TS")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE,
                                  [[1, 6]], ("C", "C"))
        setfile = _bench_set(root, [entry])
        tree = root / "tree"
        tree.mkdir()
        # C-C is 3.70 A, past 1.52 + 2.0 = 3.52: the constrained job is S.
        _bench_chain_ready(tree, entry, aligned=3.70, target=None)
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        first = _bench_plan_line(
            done.stdout, "orcamon derive ec-1/aligned-constrained --from-set")
        check("the first push step derives from the constrained Aligned EC",
              "--push 1/6" in first
              and "--push-start ec-1/aligned-constrained" in first
              and "--draft ec-1/push/s1" in first, first)
        # Each plan pass prints only the next push step, so finish them one
        # at a time and collect the line each pass prints.
        pushes = [first]
        for step in range(1, 7):
            _bench_opt(tree, f"ec-1/push/s{step}", _bench_pair_atoms(1.52))
            if step == 6:
                break
            done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                              "--set", str(setfile))
            pushes.append(next((line for line in done.stdout.splitlines()
                                if " --push " in line), ""))
        check("every push step carries --push-start ec-1/aligned-constrained",
              len(pushes) == 6 and all(pushes)
              and all("--push-start ec-1/aligned-constrained" in line
                      for line in pushes), pushes[:2])
        for step, expected in zip(pushes, range(1, 7)):
            check(f"push step {expected}/6 names its draft",
                  f"--push {expected}/6" in step
                  and f"--draft ec-1/push/s{expected}" in step, step)

        _bench_opt(tree, "ec-1/target", _bench_pair_atoms(1.52))
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        check("the Target check compares the constrained Aligned EC",
              any(line.startswith("orcamon changes ec-1/aligned-constrained "
                                  "ec-1/target --against")
                  for line in done.stdout.splitlines()),
              done.stdout[-400:])
        neb = _bench_plan_line(
            done.stdout, "orcamon derive ec-1/aligned-constrained --like ec-1/opt "
            "--neb-ts")
        check("and so does the NEB-TS", "--neb-ts ec-1/target" in neb, neb)


def test_the_benchmark_arm_plans_the_neb_ts_and_gates_its_ts():
    print("\n#278: the NEB-TS line runs from S to the Target with no guess, and a "
          "TS whose only mode moves no change in the set fails the gate")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE,
                                  [[1, 6]], ("C", "C"))
        setfile = _bench_set(root, [entry])
        tree = root / "tree"
        tree.mkdir()
        _bench_chain_ready(tree, entry, aligned=2.00, target=1.52)
        for step in range(1, 7):
            _bench_opt(tree, f"ec-1/push/s{step}", _bench_pair_atoms(2.00))
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        neb = _bench_plan_line(done.stdout,
                               "orcamon derive ec-1/aligned --like ec-1/opt --neb-ts")
        check("the NEB-TS line runs from the Aligned EC to the Target complex",
              "--neb-ts ec-1/target --neb-images 8" in neb
              and "NEB-TS Freq" in neb and "--neb-ts-guess" not in neb, neb)
        check("the Target check uses changes --against the resolved set",
              "changes ec-1/aligned ec-1/target --against ec-1/set.json"
              in done.stdout, done.stdout[-400:])

        # A two-formed-bond set whose TS mode moves an atom of no change:
        # the gate reads the set's changes, and none of them moved.
        two_atoms = [(1, "C", 0), (2, "H", 0), (3, "H", 0), (4, "H", 0),
                     (5, "H", 0), (6, "C", 1), (7, "H", 1), (8, "H", 1),
                     (9, "H", 1), (10, "H", 1)]
        two_bonds = [(1, 2, "kept"), (1, 3, "kept"), (1, 4, "kept"),
                     (1, 5, "kept"), (6, 7, "kept"), (6, 8, "kept"),
                     (6, 9, "kept"), (6, 10, "kept"),
                     (1, 6, "formed"), (2, 3, "formed")]
        two = _bench_entry("T2", two_atoms, two_bonds, smiles=("C", "C"),
                           forming=[[1, 6]])
        two_set = _bench_set(root, [two])
        tree = root / "gate"
        tree.mkdir()
        _bench_chain_ready(tree, two, aligned=2.00, target=None)
        target = list(_bench_pair_atoms(1.40))
        target[1], target[2] = ("H", 0.0, 0.45, 0.0), ("H", 0.0, -0.45, 0.0)
        for step, energy in enumerate([-75.02, -75.01, -75.00, -74.99,
                                       -75.00, -75.01], 1):
            _bench_opt(tree, f"ec-1/push/s{step}", _bench_pair_atoms(1.52),
                       energy=energy)
        _bench_opt(tree, "ec-1/target", target)
        _bench_ts(tree, "ec-1/ts", _bench_pair_atoms(1.52), amplitudes={
            6: [0.0] * 27 + [0.9, 0.0, 0.0]})
        _bench_ts(tree, "ec-1/push/ts", _bench_pair_atoms(1.52),
                  imaginary=(-150.0, -90.0))
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "T2",
                          "--set", str(two_set))
        check("a TS whose mode moves no change fails the gate",
              "# ec-1: gate failed: no TS passed" in done.stdout,
              f"{(done.stdout + done.stderr)[-400:]}")


def test_the_benchmark_arm_gives_the_optimised_ec_its_cycle_limit():
    print("\nthe optimised EC's draft gets MaxIter 400, and the TS draft adds its "
          "lines to the inherited %geom block")
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE,
                                  [[1, 6]], ("C", "C"))
        setfile = _bench_set(root, [entry])
        tree = root / "opt"
        tree.mkdir()
        _bench_docker_job(tree)
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        lines = done.stdout.splitlines()
        opt = next((index for index, line in enumerate(lines)
                    if line.startswith("orcamon derive ec --point")), None)
        check("the plan names the MaxIter after the optimised EC's line",
              opt is not None and lines[opt + 1] == "# the draft's %geom block: MaxIter 400",
              f"{lines[-6:]}")
        draft = tree / "ec-1" / "opt" / "job.inp"
        text = draft.read_text() if draft.is_file() else ""
        check("the draft carries the multi-line %geom block",
              "%geom\n  MaxIter 400\nend\n" in text, text[-300:])
        with _bench_orcamon_on_path(repo, tree) as env:
            checked = subprocess.run("orcamon check ec-1/opt", shell=True, cwd=tree,
                                     env=env, capture_output=True, text=True,
                                     timeout=120)
        check("orcamon check accepts it", checked.returncode == 0,
              f"{checked.returncode} {checked.stdout[-300:]} {checked.stderr[-200:]}")

        tree = root / "ts"
        tree.mkdir()
        _bench_chain_ready(tree, entry, aligned=2.00, target=1.40)
        for step, energy in enumerate([-75.02, -75.01, -75.00, -74.99,
                                       -75.00, -75.01], 1):
            _bench_opt(tree, f"ec-1/push/s{step}", _bench_pair_atoms(1.52),
                       energy=energy)
        _bench_ts(tree, "ec-1/ts", _bench_pair_atoms(1.52),
                  imaginary=(-150.0, -90.0))
        # The optimised EC's draft carries the chain's MaxIter, which every
        # later draft inherits.
        opt_inp = tree / "ec-1" / "opt" / "job.inp"
        opt_inp.write_text(opt_inp.read_text().replace(
            "* xyz", "%geom\n  MaxIter 400\nend\n* xyz", 1))
        _bench_arm(repo, "--tree", str(tree), "--entries", "S2", "--set", str(setfile))
        draft = tree / "ec-1" / "push" / "ts" / "job.inp"
        text = draft.read_text() if draft.is_file() else ""
        check("the fallback TS draft has one %geom block with the TS lines and "
              "the inherited MaxIter",
              text.lower().count("%geom") == 1
              and "%geom\n  Calc_Hess true\n  TS_Active_Atoms {0 5} end\n"
                  "  MaxIter 400\nend\n" in text, text[-400:])


def test_the_benchmark_arm_merges_duplicates():
    print("\n#278: a passing TS that agrees on energy, frequency and every set "
          "bond is a duplicate; a second bond 0.03 A apart is not")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # A flexible guest gives the run two encounter complexes; the set is
        # the methane pair's system, which the EC geometry is.
        run_entry = _bench_pair_entry("D2", _BENCH_METHANE, _BENCH_BUTANE,
                                      [[1, 6]], ("C", "CCCC"))
        entry = _bench_pair_entry("D2", _BENCH_METHANE, _BENCH_METHANE,
                                  [[1, 6]], ("C", "C"))
        # The set also breaks C0-H1: the Reacting pair is identical in both
        # ECs and the broken bond is the one that moves.
        entry["bonds"] = [bond for bond in entry["bonds"]
                          if bond["atoms"] != [1, 2]]
        entry["bonds"].append({"atoms": [1, 2], "state": "broken"})
        setfile = _bench_set(root, [run_entry])

        def tree_with(second_y):
            tree = root / f"tree-{second_y}"
            tree.mkdir()
            _bench_ec_job(tree)
            _bench_crest(tree, "crest/B", 2)
            for ec in ("ec-1", "ec-2"):
                _bench_opt(tree, f"{ec}/opt", _bench_pair_atoms(2.00))
                _bench_write_set(tree, ec, entry)
                _bench_opt(tree, f"{ec}/aligned-constrained", _bench_pair_atoms(2.00))
                _bench_opt(tree, f"{ec}/aligned", _bench_pair_atoms(2.00))
                for step in range(1, 7):
                    _bench_opt(tree, f"{ec}/push/s{step}",
                               _bench_pair_atoms(2.00))
                target = list(_bench_pair_atoms(1.40))
                target[1] = ("H", 0.0, 2.20, 0.0)
                _bench_opt(tree, f"{ec}/target-constrained", target)
                _bench_opt(tree, f"{ec}/target", target)
                atoms = list(_bench_pair_atoms(1.52))
                # The Reacting pair (atoms 0-5) is 1.52 A in both ECs; the
                # broken bond's distance (atoms 0-1) runs from 1.10 A to the
                # second value, 0.04 A apart on the second EC.
                atoms[1] = ("H", 0.0, 1.10 if ec == "ec-1" else second_y, 0.0)
                _bench_ts(tree, f"{ec}/ts", atoms, amplitudes=_BENCH_TS_MODE)
            return tree

        tree = tree_with(1.10)
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "D2",
                          "--set", str(setfile))
        check("a TS agreeing on every set bond is a duplicate",
              "# ec-2: duplicate" in done.stdout
              and "ec-2/ts/irc" not in done.stdout,
              f"{(done.stdout + done.stderr)[-400:]}")
        check("EC 1 goes on to its IRC", "ec-1/ts/irc" in done.stdout,
              done.stdout[-300:])

        tree = tree_with(1.14)
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "D2",
                          "--set", str(setfile))
        check("a second set bond 0.03 A apart is not a duplicate: its IRC is written",
              "# ec-2: duplicate" not in done.stdout
              and "ec-2/ts/irc" in done.stdout,
              f"{(done.stdout + done.stderr)[-400:]}")


def test_the_benchmark_duplicate_measures_each_ecs_own_pairs():
    print("\n#283: two ECs that resolved the set to equivalent atoms, and reach the "
          "same TS, are duplicates")
    import sys
    import types
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import arm

    # EC atoms: 0 C, 1 O (formaldehyde), 2 O, 3 H, 4 H (water). The set forms
    # O2-C0 and H-O1 and breaks O2-H. ec-1 resolved the moving H to 3, ec-2 to
    # 4; the two TSs are the same up to the swap of the water hydrogens.
    pairs = {"ec-1": [(2, 0), (3, 1), (2, 3)], "ec-2": [(2, 0), (4, 1), (2, 4)]}
    ts = {"ec-1/ts": {(2, 0): 1.9, (3, 1): 1.3, (2, 3): 1.2,
                      (4, 1): 2.9, (2, 4): 0.97},
          "ec-2/ts": {(2, 0): 1.9, (4, 1): 1.3, (2, 4): 1.2,
                      (3, 1): 2.9, (2, 3): 0.97}}

    class View:
        def energy(self, job):
            return -20.0

        def imaginary(self, job):
            return [{"mode": 6, "cm1": -900.0}]

        def measure(self, job, one, other, point=None):
            return ts[job][(one, other)]

        def exists(self, job):
            return job in ts

    view = View()
    # The gate passes both TSs on the set's changes: both atoms of the first
    # change, (2, 0), are among the mode's atoms.
    view.reader = types.SimpleNamespace(
        json=lambda *argv: {"mode": {"atoms": [{"atom": 2}, {"atom": 0},
                                               {"atom": 1}]}})
    plan = types.SimpleNamespace(view=view, set_pairs=lambda ec: pairs[ec])
    check("ec-2's TS is a duplicate of ec-1's: the same saddle up to the water "
          "hydrogen swap",
          arm.duplicate(plan, "ec-2/ts", 2, "ec-2") == "ec-1",
          f"{arm.duplicate(plan, 'ec-2/ts', 2, 'ec-2')}")

    # The same two ECs whose TSs differ in one set bond by more than the arm's
    # 0.02 A tolerance are not duplicates.
    ts["ec-2/ts"][(4, 1)] = 1.35
    check("a set bond 0.05 A apart is not a duplicate",
          arm.duplicate(plan, "ec-2/ts", 2, "ec-2") is None,
          f"{arm.duplicate(plan, 'ec-2/ts', 2, 'ec-2')}")


def test_the_benchmark_arm_reads_the_irc_ends():
    print("\n#278: the RC is the IRC end with fewer set bonds bonded, ties to the "
          "larger sum of their distances")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE,
                                  [[1, 6]], ("C", "C"))
        setfile = _bench_set(root, [entry])

        def tree_with(distances, name):
            tree = root / name
            tree.mkdir()
            _bench_chain_ready(tree, entry, aligned=2.00, target=1.52)
            for step in range(1, 7):
                _bench_opt(tree, f"ec-1/push/s{step}", _bench_pair_atoms(2.00))
            _bench_ts(tree, "ec-1/ts", _bench_pair_atoms(1.50),
                      amplitudes=_BENCH_TS_MODE)
            _bench_irc(tree, "ec-1/ts/irc", distances=distances)
            return tree

        # The product end first: the last point has no bonded pair, so it is
        # the RC and its RC is written from point 4.
        tree = tree_with((1.00, 1.20, 1.40, 1.60, 1.80, 2.00, 2.10, 2.20),
                         "product-first")
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        rc_lines = [line for line in done.stdout.splitlines()
                    if line.startswith("orcamon derive ec-1/ts/irc --point")
                    and "--draft ec-1/ts/RC" in line]
        check("with the product end first, the RC comes from the last point",
              rc_lines and "--point 4" in rc_lines[0]
              and "--inhess ec-1/ts" in rc_lines[0], f"{rc_lines}")
        _bench_opt(tree, "ec-1/ts/RC", _bench_pair_atoms(2.20))
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        pc_lines = [line for line in done.stdout.splitlines()
                    if line.startswith("orcamon derive ec-1/ts/irc --point")
                    and "--draft ec-1/ts/PC" in line]
        check("the PC derives from the 1.00 A end",
              pc_lines and "--point -3" in pc_lines[0]
              and "--inhess ec-1/ts" in pc_lines[0], f"{pc_lines}")

        # Both ends hold the one formed bond: the tie goes to the larger sum,
        # so the 1.80 A end is the RC, not the 1.60 A end.
        tree = tree_with((1.60, 1.65, 1.70, 1.75, 1.76, 1.77, 1.78, 1.80),
                         "tie")
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        rc_lines = [line for line in done.stdout.splitlines()
                    if line.startswith("orcamon derive ec-1/ts/irc --point")
                    and "--draft ec-1/ts/RC" in line]
        check("a tie on the bond count goes to the larger distance sum",
              rc_lines and "--point 4" in rc_lines[0], f"{rc_lines}")


def test_the_benchmark_arm_reads_the_ecs_own_elements():
    print("\n#283: the arm reads each set atom's element from the EC that resolved it, "
          "not from the partners' atom order")
    import sys
    import types
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import arm

    # Cordero's radii, as `connectivity`'s bond rule tabulates them: every
    # expected value here is computed from these, never from the arm's own.
    radius = {"C": 0.76, "O": 0.66, "H": 0.31}
    drift = radius["C"] + radius["O"] + 2.0
    bonded = 1.2 * (radius["C"] + radius["O"])

    # Water's O adding to formaldehyde's C: the set's only change is A0-B0.
    # Docking makes the smaller partner the host, so a B-host EC numbers B's
    # atoms first (O0 H1) and A's after it (C2 O3 H4 H5).
    document = {"schema": 1,
                "partners": [{"label": "A", "elements": ["C", "O", "H", "H"]},
                             {"label": "B", "elements": ["O", "H"]}],
                "changes": [{"atoms": [["A", 0], ["B", 0]], "classes": [0, 0],
                             "kind": "formed"}],
                "reacting_pair": 0}

    def fake(resolved, distance):
        copy = dict(document, resolved={"job": "ec-1/opt", "changes": [resolved]})

        class View:
            def finished(self, job):
                return True

            def measure(self, job, one, other, point=None):
                return distance

        plan = types.SimpleNamespace(view=View())
        plan.set_document = lambda ec: copy
        plan.set_elements = lambda ec: arm.Plan.set_elements(plan, ec)
        return plan

    for what, resolved in (("A first", [0, 4]), ("B first", [2, 0])):
        for distance in (3.2, 3.6):
            expected = ("ec-1/aligned" if distance < drift
                        else "ec-1/aligned-constrained")
            plan = fake(resolved, distance)
            check(f"{what}: a forming pair at {distance} A against the radii's "
                  f"{drift:.2f} A drift limit starts from "
                  f"{expected.split('/')[-1]}",
                  arm.Plan.source(plan, "ec-1") == expected,
                  f"{arm.Plan.source(plan, 'ec-1')}")

    elements = fake([2, 0], 3.2).set_elements("ec-1")
    limit = arm.bond_limit(elements[2], elements[0])
    check("the B-host EC's C-O pair is bonded at 1.45 A and not at 3.0 A, by the "
          "radii's own limit",
          1.45 < limit < 3.0 and abs(limit - bonded) < 1e-9,
          f"limit {limit:.3f} (expected {bonded:.3f}) on "
          f"{elements[2]}-{elements[0]}")


def test_the_benchmark_arm_retries_an_endpoint_once():
    print("\n#262: an endpoint with one imaginary mode is displaced once, and a "
          "second failure ends the chain")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE,
                                  [[1, 6]], ("C", "C"))
        setfile = _bench_set(root, [entry])

        def tree_with(retry_imaginary, retry_cm1=-80.0):
            tree = root / f"tree-{retry_imaginary}-{retry_cm1}"
            tree.mkdir()
            _bench_chain_ready(tree, entry, aligned=2.00, target=1.52)
            for step in range(1, 7):
                _bench_opt(tree, f"ec-1/push/s{step}", _bench_pair_atoms(2.00))
            _bench_ts(tree, "ec-1/ts", _bench_pair_atoms(1.50),
                      amplitudes=_BENCH_TS_MODE)
            _bench_irc(tree, "ec-1/ts/irc", distances=(2.10, 2.00, 1.90, 1.80,
                                                       1.60, 1.40, 1.20, 1.00))
            _bench_opt(tree, "ec-1/ts/RC", _bench_pair_atoms(2.10),
                       values=[0.0] * 6 + [-50.0] + [30.0 + i for i in range(
                           len(_bench_pair_atoms(2.10)) * 3 - 7)])
            if retry_imaginary:
                _bench_opt(tree, "ec-1/ts/RC-2", _bench_pair_atoms(2.10),
                           values=[0.0] * 6 + [retry_cm1] + [30.0 + i for i in range(
                               len(_bench_pair_atoms(2.10)) * 3 - 7)])
            return tree

        tree = tree_with(False)
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        displace = _bench_plan_line(done.stdout, "orcamon displace ec-1/ts/RC")
        check("the imaginary RC is displaced along its mode into RC-2",
              "--mode 6" in displace and "--draft ec-1/ts/RC-2" in displace
              and "orcamon run ec-1/ts/RC-2 --no-focus" in done.stdout,
              f"{displace} / {(done.stdout + done.stderr)[-300:]}")
        check("and the retry starts from the endpoint's own Hessian, not the TS's "
              "(#297)", _bench_option(displace, "--inhess") == "ec-1/ts/RC",
              displace)

        tree = tree_with(True)
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        check("a second imaginary RC ends the chain as endpoints failed",
              "# ec-1: endpoints failed" in done.stdout
              and "orcamon displace" not in done.stdout
              and "--draft ec-1/ts/PC" not in done.stdout,
              f"{(done.stdout + done.stderr)[-400:]}")

        tree = tree_with(True, retry_cm1=-40.0)
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile))
        check("an RC-2 whose only mode is -40 cm-1 is a soft mode: the chain goes "
              "on to the PC and says so",
              "endpoints failed" not in done.stdout
              and "--draft ec-1/ts/PC" in done.stdout
              and "soft mode" in done.stdout,
              f"{(done.stdout + done.stderr)[-400:]}")


def test_the_benchmark_arm_divides_the_cores():
    print("\n#262: PALn is the cores divided between the chains, rounded down")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        three = _bench_pair_entry("S3", _BENCH_METHANE, _BENCH_BUTANE,
                                  [[1, 6]], ("C", "CCCC"))
        one = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE,
                                [[1, 6]], ("C", "C"))
        setfile = _bench_set(root, [three])
        tree = root / "three"
        tree.mkdir()
        _bench_crest(tree, "crest/B", 5)
        for cores, expected in ((24, "PAL8"), (4, None), (100, "PAL32")):
            done = _bench_arm(repo, "--tree", str(tree), "--entries", "S3",
                              "--set", str(setfile), "--cores", str(cores))
            opt = _bench_plan_line(done.stdout, "orcamon derive ec --point")
            keywords = _bench_option(opt, "--keywords")
            check(f"{cores} cores over three chains gives {expected or 'no PAL'}",
                  keywords is not None and (expected in keywords if expected
                                            else "PAL" not in keywords),
                  f"{opt} / {(done.stdout + done.stderr)[-200:]}")
        tree = root / "one"
        tree.mkdir()
        _bench_ec_job(tree)
        setfile = _bench_set(root, [one])
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S2",
                          "--set", str(setfile), "--cores", "10")
        opt = _bench_plan_line(done.stdout, "orcamon derive ec --point")
        check("10 cores over one chain gives PAL8",
              "PAL8" in (_bench_option(opt, "--keywords") or ""), opt)


def test_the_benchmark_arm_gives_crest_the_cores():
    print("\n#293: the conformer search runs on the run's cores, as the ORCA jobs do")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _bench_pair_entry("S3", _BENCH_METHANE, _BENCH_BUTANE,
                                  [[1, 6]], ("C", "CCCC"))
        setfile = _bench_set(root, [entry])
        for cores in ("8", "24"):
            # A tree of its own each time: --dry --tree writes the drafts.
            tree = root / f"tree-{cores}"
            tree.mkdir()
            done = _bench_arm(repo, "--tree", str(tree), "--entries", "S3",
                              "--set", str(setfile), "--cores", cores)
            crest = _bench_plan_line(done.stdout, "orcamon derive partners/B --crest")
            check(f"under --cores {cores} the CREST draft takes --threads {cores}",
                  _bench_option(crest, "--threads") == cores,
                  f"{crest!r} / {(done.stdout + done.stderr)[-300:]}")


def test_the_benchmark_arm_lines_run_past_argument_checking():
    print("\n#262: every line --dry prints for R4 and R75 runs past argparse")
    import json
    import re
    import shlex
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    values = {"END": "1.4000", "START": "2.1000", "K": "5", "N": "6", "P": "1",
              "IRC_RC_POINT": "2", "IRC_PC_POINT": "8", "MODE": "6",
              "OPT_TIMEOUT": "1", "PUSH_TIMEOUT": "1", "TS_TIMEOUT": "1",
              "NEB_TIMEOUT": "1", "IRC_TIMEOUT": "1", "DOCK_TIMEOUT": "1",
              "CREST_TIMEOUT": "1", "ALIGNED_TIMEOUT": "1",
              "TARGET_TIMEOUT": "1"}

    def usage_failure(done):
        text = (done.stdout + done.stderr).lower()
        if done.returncode != 2:
            return False
        if ("usage:" in text or "unrecognized arguments" in text
                or "the following arguments are required" in text):
            return True
        # A handler's own refusal of the line's arguments: `orcamon:` and
        # exit 2, as `--guest-points` on a job with no path prints. A
        # missing job is the synthetic tree's, not the line's arguments.
        return "orcamon:" in text and "no such job" not in text

    def argparse_failure(done):
        text = (done.stdout + done.stderr).lower()
        return done.returncode == 2 and (
            "usage:" in text or "unrecognized arguments" in text
            or "the following arguments are required" in text)

    def checkable(line, tree, env):
        """Whether the jobs a line addresses are in the state its command
        needs (a finished job, or a partner draft `dock` accepts): a refusal
        on an unfinished synthetic tree is the tree's state, not the line's
        arguments."""
        argv = shlex.split(line)
        if argv[1] == "new":
            return True
        jobs = argv[2:4] if argv[1] == "dock" else argv[2:3]
        for job in jobs:
            shown = subprocess.run(["orcamon", "show", job, "--json"], cwd=tree,
                                   env=env, capture_output=True, text=True,
                                   timeout=60)
            try:
                document = json.loads(shown.stdout)
            except ValueError:
                return False
            status = ((document or {}).get("job") or {}).get("status")
            if status != "finished" and not job.startswith("partners/"):
                return False
        return True

    def fill(line):
        # A quoted SMILES is data: a placeholders' name is not a placeholder
        # inside it (`[N+:1]` holds an N, and N is the TS step's name).
        parts = re.split(r"('[^']*')", line)
        return "".join(part if part.startswith("'") else
                       _fill_placeholders(part, values) for part in parts)

    def _fill_placeholders(text, values):
        for name, value in values.items():
            text = re.sub(rf"\b{name}\b", value, text)
        return text

    one = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE,
                            [[1, 6]], ("C", "C"))
    one["mapped"] = "[CH4:1].[CH4:2]>>[CH3:1][CH3:2]"
    one_set = _bench_set(Path(tempfile.mkdtemp()), [one])
    cases = [("R4", ()), ("R75", ()), ("S2", ("--set", str(one_set))),
             ("R4", ("--given", "explore")), ("R1", ("--given", "product")),
             ("R4", ("--given", "set")), ("R4", ("--peak-guess",))]

    problems, focus, solvent = [], [], []
    with _bench_orcamon_on_path(repo, None) as env:
        for entry_id, extra in cases:
            done = _bench_arm(repo, "--entries", entry_id, *extra)
            check(f"{entry_id}'s plan is printed", done.returncode == 0,
                  (done.stdout + done.stderr)[-400:])
            plans, current = [], None
            for line in done.stdout.splitlines():
                if line.startswith(("# run ", "# explore ")):
                    current = []
                    plans.append(current)
                elif current is not None and (line.startswith("orcamon ")
                                              or line.startswith("mkdir ")):
                    current.append(fill(line))
            check(f"{entry_id} prints at least one run's lines", plans and plans[0],
                  done.stdout[:200])
            # The given-set, given-product and exploration lines plan the
            # commands an exploration runs; the peak-guess experiment still
            # plans the chain's own steps, which this test runs.
            command_plan = "--peak-guess" not in extra
            for lines in plans:
                for line in lines:
                    if not line.startswith("orcamon "):
                        continue
                    if not command_plan and line.split()[1] in (
                            "new", "derive", "dock", "displace", "run") \
                            and "--no-focus" not in line:
                        focus.append(f"{entry_id}: {line}")
                    if not command_plan and ("--solvent" in line or "ALPB(" in line):
                        solvent.append(f"{entry_id}: {line}")
            if command_plan:
                scratch = Path(tempfile.mkdtemp())
                for lines in plans:
                    for line in lines:
                        if not line.startswith("orcamon "):
                            continue
                        ran = subprocess.run(line + " --help", shell=True,
                                             cwd=scratch, env=env,
                                             capture_output=True, text=True,
                                             timeout=120)
                        if ran.returncode != 0 or "usage:" not in (
                                ran.stdout + ran.stderr).lower():
                            problems.append(f"{entry_id}: {line} -> "
                                            f"{(ran.stdout + ran.stderr)[:200]}")
                continue
            for number, lines in enumerate(plans, 1):
                with tempfile.TemporaryDirectory() as tmp:
                    tree = Path(tmp) / "tree"
                    tree.mkdir()
                    for line in lines:
                        if line.startswith("mkdir "):
                            subprocess.run(shlex.split(line), cwd=tree, check=False)
                            continue
                        ran = subprocess.run(line, shell=True, cwd=tree, env=env,
                                             capture_output=True, text=True,
                                             timeout=120)
                        if argparse_failure(ran) or (
                                usage_failure(ran)
                                and checkable(line, tree, env)):
                            problems.append(f"{entry_id} run {number}: {line} -> "
                                            f"{(ran.stdout + ran.stderr)[:200]}")
    check("no printed line is refused by argparse, or by a handler on a "
          "finished job", not problems, f"{problems[:4]}")
    check("every writer and run line takes --no-focus", not focus, f"{focus[:4]}")
    check("the level is bare XTB: no solvent and no ALPB keyword", not solvent,
          f"{solvent[:4]}")

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "tree"
        tree.mkdir()
        with _bench_orcamon_on_path(repo, tree) as env:
            wrong = subprocess.run("orcamon measure ts/irc 0 1 --point -2 --measure",
                                   shell=True, cwd=tree, env=env,
                                   capture_output=True, text=True, timeout=60)
        check("the check sees a wrong flag: --measure is not a measure option",
              usage_failure(wrong), f"{wrong.returncode} {wrong.stderr[-200:]}")
        with _bench_orcamon_on_path(repo, tree) as env:
            subprocess.run("mkdir -p partners", shell=True, cwd=tree, check=True)
            for name in ("A", "B"):
                subprocess.run(f"orcamon new --smiles 'C' --no-focus --draft partners/{name}",
                               shell=True, cwd=tree, env=env, capture_output=True,
                               text=True, timeout=120)
            refusal = subprocess.run(
                "orcamon dock partners/A partners/B --host-atom 0 --guest-atom 0 "
                "--guest-points 1,2,3 --no-focus --draft ec-2",
                shell=True, cwd=tree, env=env, capture_output=True, text=True,
                timeout=60)
        check("the check sees a handler's own refusal of the line's arguments",
              usage_failure(refusal) and "guest-points" in
              (refusal.stdout + refusal.stderr), f"{refusal.returncode} "
              f"{(refusal.stdout + refusal.stderr)[-300:]}")


def test_the_benchmark_arm_dry_starts_no_binary():
    print("\n#262: --dry starts no ORCA, xtb or CREST")
    import os
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        log = base / "calls.log"
        bin_dir = base / "bin"
        bin_dir.mkdir()
        for name in ("orca", "xtb", "crest"):
            script = bin_dir / name
            script.write_text(
                "#!/bin/sh\n"
                f'echo "{name} $@" >> "$ORCAMON_TEST_CALLS"\n'
                'if [ "$1" = "--version" ]; then\n'
                f'  echo "{name} version 1.0 (fake)"\n'
                "  exit 0\n"
                "fi\n"
                "exit 0\n")
            script.chmod(0o755)
        for n in range(10):
            (bin_dir / f"orca_{n}").write_text("")
        env = dict(os.environ)
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
        env["ORCAMON_TEST_CALLS"] = str(log)
        env["TMPDIR"] = str(base / "scratch")
        (base / "scratch").mkdir()
        done = _bench_arm(repo, "--entries", "R4", "--keep", env=env)
        check("the dry mode still plans the run", done.returncode == 0,
              (done.stdout + done.stderr)[-400:])
        check("no stand-in recorded a call",
              not log.exists() or not log.read_text().strip(),
              log.read_text() if log.exists() else "")
        outputs = [path for path in (base / "scratch").rglob("*")
                   if path.is_file() and path.suffix in (".out", ".log", ".toml")]
        check("no job output was written under the scratch root",
              not outputs, f"{outputs[:4]}")


def test_the_benchmark_arm_is_documented_and_freezes_orcamon():
    print("\n#262: the dry mode is documented")
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    readme = (repo / "docs" / "skill-evals" / "README.md").read_text()
    for flag in ("`--arm`", "`--dry`", "`--entries`", "`--cores`"):
        check(f"the flag table names {flag}", flag in readme, readme[:200])


def _bench_arm_env(base, log, tree, prepared, fail=None):
    """The arm's own process environment: the stand-ins' own variables, and
    the PATH ORCA first so a call to it would be recorded."""
    import os

    env = dict(os.environ)
    path_bin = base / "path-bin"
    # `orcamon run` refuses a PALn input when no `mpirun` is on PATH, and the
    # arm writes PALn from its cores: without this the chain passed only on a
    # machine with MPI installed and failed at its first ORCA job on CI's
    # runner. Only its presence is checked; the stand-in ORCA never calls it,
    # so a call fails loudly.
    path_bin.mkdir(parents=True, exist_ok=True)
    mpirun = path_bin / "mpirun"
    mpirun.write_text("#!/bin/sh\n"
                      'echo "stand-in mpirun was called: $@" >&2\n'
                      "exit 1\n")
    mpirun.chmod(0o755)
    env["PATH"] = str(path_bin) + os.pathsep + env.get("PATH", "")
    env["ORCAMON_TEST_CALLS"] = str(log)
    env["ORCAMON_TEST_PATH_CALLS"] = str(base / "path-calls.log")
    env["ORCAMON_TEST_TREE"] = str(tree)
    env["ORCAMON_TEST_PREPARED"] = str(prepared)
    env.pop("ORCAMON_TEST_FAIL", None)
    env.pop("ORCAMON_TEST_FAIL_IF", None)
    env.pop("ORCAMON_TEST_LATE_FAIL", None)
    env.pop("ORCAMON_TEST_SLEEP", None)
    env.pop("ORCAMON_TEST_PIDFILE", None)
    env.pop("ORCAMON_TEST_TOPOLOGY", None)
    if fail:
        env["ORCAMON_TEST_FAIL"] = fail
    return env


def _bench_arm_run(repo, base, standins, outcomes, out, *extra, env=None, timeout=600,
                   chain_experiment=True):
    """`run.py --benchmark --arm procedure` with the stand-ins the test
    wrote, and its own scratch root under `base`. `chain_experiment` adds
    `--peak-guess`, the labelled experiment line that drives the chain
    directly: the chain tests use it, since the shipped given-set and
    given-product lines run through `orcamon explore`."""
    import os
    import subprocess
    import sys

    env = dict(env or os.environ)
    env["TMPDIR"] = str(base / "scratch")
    (base / "scratch").mkdir(parents=True, exist_ok=True)
    return subprocess.run(
        [sys.executable, str(repo / "docs" / "skill-evals" / "run.py"),
         "--benchmark", "--arm", "procedure",
         "--orca", str(standins["orca"]), "--xtb", str(standins["xtb"]),
         "--crest", str(standins["crest"]),
         "--outcomes", str(outcomes), "--out", str(out),
         *extra, *(["--peak-guess"] if chain_experiment else [])],
        capture_output=True, text=True, timeout=timeout, env=env)


def test_the_benchmark_exploration_line_scores_a_pair():
    print("\n#285: a stand-in exploration scores both of a pair's references and "
          "records the funnel")
    import json
    import os
    import sys
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import arm as procedure
    from benchmark import record

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        items = [
            {"rank": 1, "second": True, "target": _explore_target(True),
             "push": [0.0, 0.006, 0.004, 0.002, 0.001, 0.0005],
             "ts": {"ts_energy": -74.98}},
            {"rank": 2, "second": False, "target": _explore_target(False),
             "push": [0.0, 0.004, 0.003, 0.002, 0.001, 0.0005],
             "ts": {"ts_energy": -74.99}},
        ]
        folder, prepared, standins = _explore_ts_folder(base, items)
        tree = base / "runs" / "explore-1"
        tree.parent.mkdir(parents=True)
        folder.rename(tree)

        atoms = [(1, "C", 0), (2, "H", 0), (3, "H", 0), (4, "H", 0),
                 (5, "H", 0), (6, "C", 1), (7, "H", 1), (8, "H", 1),
                 (9, "H", 1), (10, "H", 1)]
        kept = [(1, 2, "kept"), (1, 3, "kept"), (1, 4, "kept"),
                (1, 5, "kept"), (6, 7, "kept"), (6, 8, "kept"),
                (6, 9, "kept"), (6, 10, "kept")]
        entry_one = _bench_entry("T1", atoms,
                                 kept + [(1, 6, "formed"), (2, 3, "formed")],
                                 smiles=("C", "C"), forming=[[1, 6]])
        entry_two = _bench_entry("T2", atoms, kept + [(1, 6, "formed")],
                                 smiles=("C", "C"), forming=[[1, 6]])
        document = {"entries": [entry_one, entry_two],
                    "source": {"commit": "synthetic"}}

        bin_dir = base / "explore-bin"
        bin_dir.mkdir()
        shim = bin_dir / "orcamon"
        shim.write_text(f"#!{sys.executable}\nimport sys\n"
                        f"sys.path.insert(0, {str(repo / 'src')!r})\n"
                        "from orcamon.cli import main\n"
                        "raise SystemExit(main(sys.argv[1:]))\n")
        shim.chmod(0o755)
        env = dict(os.environ)
        env["ORCAMON_TEST_TREE"] = str(tree)
        env["ORCAMON_TEST_PREPARED"] = str(prepared)
        env["ORCAMON_TEST_CALLS"] = str(base / "calls.log")
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")

        class FakeArm:
            bin = bin_dir
            scratch = base / "arm-scratch"

            def check_env(self, where):
                return {**env, "PWD": str(where)}

            def root_env(self, where, driver):
                return self.check_env(where)

        outcomes = base / "outcomes.jsonl"
        results = procedure.run_exploration(
            FakeArm(), base, document,
            {"ORCA": standins["orca"], "xtb": standins["xtb"],
             "CREST": standins["crest"]},
            1, 600, outcomes, wanted=None, log=lambda *args: None)
        lines = [json.loads(line) for line in outcomes.read_text().splitlines()
                 if line.strip() and '"entry"' in line]
        check("both of the pair's references are scored as hits",
              len(results) == 2 and all(line["verdict"] == "hit" for line in lines),
              f"{lines[:2]}")
        funnel = (lines[-1] if lines else {}).get("funnel") or {}
        check("the funnel counts the Candidates, screen, push and TS stages",
              funnel.get("Candidates") == 2 and funnel.get("stable") == 2
              and funnel.get("under the ceiling") == 2
              and funnel.get("reference reached") == 2,
              f"{funnel}")
        data = record.build(document, lines, {})
        check("the record's exploration section carries the funnel and a pair row",
              data["exploration"]["funnel"]["reference reached"] == 2
              and data["exploration"]["pairs"]
              and data["exploration"]["pairs"][0]["hits"] == 2,
              f"{data['exploration']}")
        text = record.render(document, data, [])
        check("the record renders the exploration line",
              "## The exploration line" in text
              and "reference reached" in text, text[-600:])


# The given-set and given-product lines' synthetic pair, mapped with every
# atom explicit so the mapping is balanced: two methanes to ethane and H2, and
# methane and water to methanol and H2 (the screen's unstable product).
_BENCH_MAPPED_ETHANE = (
    "[H:2][C:1]([H:3])([H:4])[H:5].[H:7][C:6]([H:8])([H:9])[H:10]>>"
    "[H:4][C:1]([H:3])([H:5])[C:6]([H:8])([H:9])[H:10].[H:2][H:7]")
_BENCH_MAPPED_METHANOL = (
    "[H:2][C:1]([H:3])([H:4])[H:5].[H:7][O:6][H:8]>>"
    "[H:3][C:1]([H:4])([H:5])[O:6][H:8].[H:2][H:7]")


def _bench_explore_hit_entry():
    """The pair the given-set and given-product runs search: two methanes
    whose four-change set forms the C-C and H-H bonds while breaking one C-H
    on each side."""
    atoms = [(1, "C", 0), (2, "H", 0), (3, "H", 0), (4, "H", 0), (5, "H", 0),
             (6, "C", 1), (7, "H", 1), (8, "H", 1), (9, "H", 1), (10, "H", 1)]
    bonds = [(1, 3, "kept"), (1, 4, "kept"), (1, 5, "kept"),
             (6, 8, "kept"), (6, 9, "kept"), (6, 10, "kept"),
             (1, 2, "broken"), (6, 7, "broken"),
             (1, 6, "formed"), (2, 7, "formed")]
    entry = _bench_entry("S2", atoms, bonds, smiles=("C", "C"),
                         forming=[[1, 6]])
    entry["mapped"] = _BENCH_MAPPED_ETHANE
    return entry


def _bench_explore_unstable_entry():
    """The pair whose screen product rearranges: methane and water, mapped to
    methanol and H2, with the stand-in's methanol moving."""
    atoms = [(1, "C", 0), (2, "H", 0), (3, "H", 0), (4, "H", 0), (5, "H", 0),
             (6, "O", 1), (7, "H", 1), (8, "H", 1)]
    bonds = [(1, 3, "kept"), (1, 4, "kept"), (1, 5, "kept"), (6, 8, "kept"),
             (1, 2, "broken"), (6, 7, "broken"),
             (1, 6, "formed"), (2, 7, "formed")]
    entry = _bench_entry("U1", atoms, bonds, smiles=("C", "O"),
                         forming=[[1, 6]])
    entry["mapped"] = _BENCH_MAPPED_METHANOL
    return entry


def _bench_screen_results(ethane=-19.5):
    """The screen stand-in's energies, keyed by a species'
    `smiles|charge|unpaired`: ethane and H2 hold their graphs, methanol moves
    its last atom and so rearranges. Two methanes at -10 Eh each are -20 Eh
    together, so ethane at -19.5 Eh is 0.5 Eh below them: (-313) kcal/mol.
    At -18.9 Eh it is (+0.1 Eh) 62.75 kcal/mol above them, past the
    +250 kJ/mol default."""
    return {
        "C|0|0": {"energy": -10.0},
        "O|0|0": {"energy": -10.0},
        "[H]C([H])([H])C([H])([H])[H]|0|0": {"energy": ethane},
        "[H][H]|0|0": {"energy": -1.0},
        "[H]OC([H])([H])[H]|0|0": {"energy": -40.0, "move": 5.0},
    }


def _bench_product_split():
    """The Target complex and PC of the four-change set: the carbons at a
    bond's length, and the two hydrogens that leave them for H2 together."""
    atoms = list(_bench_pair_atoms(1.40))
    atoms[1], atoms[6] = ("H", 0.0, 2.00, 0.0), ("H", 0.0, 2.90, 0.0)
    return atoms


def _bench_explore_prepared(base, ranks=(1,)):
    """The stand-in ORCA's outputs for an exploration's chain: the docking and
    each Candidate's `c<rank>/ec-1` through its Target, its TS and the PC of
    the four-change set."""
    from pathlib import Path

    target = _bench_product_split()
    entries = [{"second": False, "target": target} for _rank in ranks]
    _explore_prepare(base, list(ranks), entries)
    prepared = Path(base) / "prepared"
    for rank in ranks:
        _explore_ts_outputs(prepared, rank, second=False, product=target)
    return prepared


def test_the_benchmark_procedure_arm_runs_the_given_set_through_explore():
    print("\n#312: the given-set line enumerates its mapped reaction, then "
          "screens, pushes and searches it through explore; an entry is a hit "
          "and the screen's unstable product is no stable product")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        hit = _bench_explore_hit_entry()
        unstable = _bench_explore_unstable_entry()
        setfile = _bench_set(base, [hit, unstable])
        standins = _bench_arm_standins(base)
        # The Candidate is past the +250 kJ/mol default: a mapped folder
        # has no ceiling, so it is pushed all the same.
        screen = _screen_standin(base, _bench_screen_results(ethane=-18.9))
        prepared = _bench_explore_prepared(base, ranks=(1,))
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        outcome = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        env["FAKE_XTB_RESULTS"] = str(base / "results.json")
        env["FAKE_XTB_CALLS"] = str(base / "screen-calls.log")
        done = _bench_arm_run(repo, base, {**standins, "xtb": screen}, outcome,
                              base / "record", "--entries", "S2,U1",
                              "--set", str(setfile), "--keep", env=env,
                              chain_experiment=False)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-600:])
        lines = [json.loads(line) for line in outcome.read_text().splitlines()
                 if line.strip() and '"entry"' in line]
        by_id = {line["entry"]: line for line in lines}
        check("the enumeration, screen, push and TS all ran the mapped "
              "reaction through explore",
              (tree / "candidates.json").is_file()
              and (tree / "c1" / "ec-1" / "push" / "s1" / "job.inp").is_file()
              and (tree / "c1" / "ec-1" / "ts" / "job.inp").is_file()
              and (tree / "explore.md").is_file(),
              f"{sorted(path.name for path in tree.iterdir()) if tree.is_dir() else 'no tree'}")
        screened = json.loads((tree / "candidates.json").read_text())
        partners = sum(partner["energy_kj"] for partner in screened["partners"])
        energy = screened["candidates"][0]["screen"]["product_energy_kj"] - partners
        check("the Candidate is past 250 kJ/mol, and a mapped folder pushes "
              "it anyway",
              screened["ceiling"] is None and energy > 250
              and (tree / "c1" / "ec-1" / "push" / "s1" / "job.inp").is_file(),
              f"ceiling {screened['ceiling']} energy {energy}")
        check("the given-set line's entry is scored a hit through explore",
              by_id.get("S2", {}).get("verdict") == "hit",
              f"{by_id.get('S2')}")
        check("and the screen's unstable product is no stable product",
              by_id.get("U1", {}).get("verdict") == "no stable product"
              and by_id["U1"].get("given") == "set",
              f"{by_id.get('U1')}")


def test_the_benchmark_procedure_arm_runs_the_given_product_through_explore():
    print("\n#312: the given-product line enumerates the product's Candidates, "
          "then screens, pushes and searches them through explore")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        hit = _bench_explore_hit_entry()
        unstable = _bench_explore_unstable_entry()
        setfile = _bench_set(base, [hit, unstable])
        standins = _bench_arm_standins(base)
        screen = _screen_standin(base, _bench_screen_results())
        prepared = _bench_explore_prepared(base, ranks=(1,))
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "product-1"
        outcome = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        env["FAKE_XTB_RESULTS"] = str(base / "results.json")
        env["FAKE_XTB_CALLS"] = str(base / "screen-calls.log")
        done = _bench_arm_run(repo, base, {**standins, "xtb": screen}, outcome,
                              base / "record", "--entries", "S2,U1",
                              "--set", str(setfile), "--given", "product",
                              "--keep", env=env, chain_experiment=False)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-600:])
        lines = [json.loads(line) for line in outcome.read_text().splitlines()
                 if line.strip() and '"entry"' in line]
        by_id = {line["entry"]: line for line in lines}
        check("the product's only Candidate ran the three tiers through explore",
              (tree / "candidates.json").is_file()
              and (tree / "c1" / "ec-1" / "ts" / "job.inp").is_file()
              and (tree / "explore.md").is_file(),
              f"{sorted(path.name for path in tree.iterdir()) if tree.is_dir() else 'no tree'}")
        check("the given-product line's entry is scored a hit through explore",
              by_id.get("S2", {}).get("verdict") == "hit"
              and by_id["S2"].get("given") == "product",
              f"{by_id.get('S2')}")
        check("and the screen's unstable product is no stable product",
              by_id.get("U1", {}).get("verdict") == "no stable product",
              f"{by_id.get('U1')}")


def test_the_benchmark_procedure_arm_needs_its_binaries():
    print("\n#263: the procedure arm refuses to start without the binaries the "
          "person names, even when PATH would answer")
    import subprocess
    import sys
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        _bench_arm_standins(base)
        env = _bench_arm_env(base, base / "calls.log", base / "tree",
                             base / "prepared")
        for key in ("ORCAMON_ORCA", "ORCAMON_XTB", "ORCAMON_CREST"):
            env.pop(key, None)
        env["TMPDIR"] = str(base / "scratch")
        (base / "scratch").mkdir()
        done = subprocess.run(
            [sys.executable, str(repo / "docs" / "skill-evals" / "run.py"),
             "--benchmark", "--arm", "procedure",
             "--outcomes", str(base / "outcomes.jsonl"), "--out", str(base / "record")],
            capture_output=True, text=True, timeout=120, env=env)
        text = (done.stdout + done.stderr)
        check("it exits non-zero", done.returncode != 0, text[-300:])
        check("it names each missing binary", all(name in text for name in
                                                  ("ORCA", "xtb", "CREST")), text[-300:])
        check("it starts no process: the PATH stand-in logged nothing",
              not (base / "path-calls.log").exists(), f"{base}")
        check("it writes no outcome", not (base / "outcomes.jsonl").exists(),
              f"{base}")


def test_the_benchmark_procedure_arm_uses_only_the_given_binaries():
    print("\n#263: the arm runs the binaries it was given, never PATH's")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        prepared = _bench_arm_prepare(base)
        setfile = _bench_set(base, [_bench_arm_entry()])
        log = base / "calls.log"
        env = _bench_arm_env(base, log, tree, prepared, fail="ec-1/target")
        outcomes = base / "outcomes.jsonl"
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2", "--set", str(setfile), env=env)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-500:])
        calls = log.read_text().splitlines() if log.exists() else []
        check("the given ORCA ran, and only it",
              calls and all(line.split("|")[0] == str(standins["orca"]) for line in calls),
              f"{calls[:3]}")
        check("ORCA's xtb is the one passed with --xtb",
              calls and all(line.split("|")[2] == str(standins["xtb"]) for line in calls),
              f"{[line.split('|')[2] for line in calls[:3]]}")
        check("the PATH stand-in was never started",
              not (base / "path-calls.log").exists(), f"{base}")


def test_the_benchmark_procedure_arm_stops_at_the_wall_limit():
    print("\n#263: a run at the wall-clock limit is stopped and stored as limit")
    import json
    import os
    import tempfile
    import time
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        prepared = _bench_arm_prepare(base)
        setfile = _bench_set(base, [_bench_arm_entry()])
        pidfile = base / "orca.pid"
        outcome = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        env["ORCAMON_TEST_SLEEP"] = "1"
        env["ORCAMON_TEST_PIDFILE"] = str(pidfile)
        started = time.time()
        done = _bench_arm_run(repo, base, standins, outcome, base / "record",
                              "--entries", "S2", "--set", str(setfile),
                              "--wall-limit", "0.0014", "--keep", env=env,
                              timeout=120)
        elapsed = time.time() - started
        check("the run ends within 60 seconds of the limit", done.returncode == 0
              and elapsed < 60, f"{elapsed:.1f}s {(done.stdout + done.stderr)[-300:]}")
        lines = [json.loads(line) for line in outcome.read_text().splitlines()
                 if line.strip()] if outcome.exists() else []
        scored = [line for line in lines if line.get("entry")]
        check("the outcome is limit, naming the running job",
              scored and scored[0]["verdict"] == "limit"
              and scored[0].get("job") == "ec", f"{scored[:1]}")
        pid = int(pidfile.read_text()) if pidfile.is_file() else None
        alive = False
        if pid:
            try:
                os.kill(pid, 0)
                alive = True
            except OSError:
                alive = False
        check("no process the run started outlives it", pid is not None and not alive,
              f"pid {pid} alive {alive}")


def test_the_benchmark_procedure_arm_reports_a_failed_job():
    print("\n#263: a failed job ends its chain and the run names it")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        prepared = _bench_arm_prepare(base)
        setfile = _bench_set(base, [_bench_arm_entry()])
        outcome = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared,
                             fail="ec-1/target")
        done = _bench_arm_run(repo, base, standins, outcome, base / "record",
                              "--entries", "S2", "--set", str(setfile), "--keep",
                              env=env)
        check("the run exits 0 and stops at the failed chain", done.returncode == 0,
              (done.stdout + done.stderr)[-400:])
        run_json = json.loads((tree / "run.json").read_text()) \
            if (tree / "run.json").is_file() else {}
        check("run.json names the failed job",
              run_json.get("failed_job") == "ec-1/target", f"{run_json}")
        lines = [json.loads(line) for line in outcome.read_text().splitlines()
                 if line.strip()]
        scored = [line for line in lines if line.get("entry")]
        check("the stored outcome is job failed, naming it",
              scored and scored[0]["verdict"] == "job failed"
              and scored[0].get("job") == "ec-1/target", f"{scored[:1]}")


def test_the_benchmark_arm_asks_show_before_a_search_fails():
    print("\n#302: a conformer search whose `wait` exits non-zero is failed only "
          "when `show` says so, and a failure names its line, its exit and "
          "what `show` said")
    import json
    import subprocess
    import sys
    import tempfile
    import threading
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import arm, scorer

    # The seam is the arm's own reading of a `wait` that ended: no stand-in
    # makes the real `orcamon wait` meet a finished job `stopped` (that is
    # the transient #302 saw and could not name), so the results `wait` and
    # `show` return are given here, and the decision on them is what is
    # checked.
    line = "orcamon wait crest/B --until done --timeout 100"

    def ran(code, text=""):
        return subprocess.CompletedProcess(["orcamon"], code, text, "")

    def decide(first, shows, rewaits=(), over=False):
        shows, rewaits, logged, calls = list(shows), list(rewaits), [], []

        def wait():
            calls.append(1)
            return line, rewaits.pop(0)
        outcome, failure = arm._search_waited(
            "crest/B", line, first, wait=wait, shown=lambda: shows.pop(0),
            over=lambda: over, log=logged.append)
        return outcome, failure, logged, len(calls)

    outcome, failure, logged, calls = decide(
        ran(1, "crest/B: met --until done (stopped)"), ["finished"])
    check("a `wait` that met it stopped, when `show` says finished, goes on",
          outcome == "finished" and failure is None and calls == 0,
          f"{outcome} {failure} {calls}")
    check("and the log names the line, its exit, its output and `show`'s word",
          logged and line in logged[0] and "exited 1" in logged[0]
          and "finished" in logged[0] and "(stopped)" in logged[0], f"{logged}")

    outcome, failure, logged, calls = decide(ran(1, "met (failed)"), ["failed"])
    check("one `show` calls failed is failed, with what both said",
          outcome == "failed" and failure == {
              "line": line, "exit": 1, "output": "met (failed)", "show": "failed"},
          f"{outcome} {failure}")

    outcome, failure, logged, calls = decide(ran(1), ["running"], [ran(0)])
    check("one `show` says still runs is waited for again, and goes on when "
          "that wait is met", outcome == "finished" and calls == 1,
          f"{outcome} {calls}")

    outcome, failure, logged, calls = decide(
        ran(1), ["running"] * (arm.SEARCH_REWAITS + 1),
        [ran(1)] * arm.SEARCH_REWAITS)
    check(f"a wait that keeps failing is run again {arm.SEARCH_REWAITS} times, "
          "then failed", outcome == "failed" and calls == arm.SEARCH_REWAITS,
          f"{outcome} {calls}")

    outcome, failure, logged, calls = decide(ran(4), ["running"], over=True)
    check("past the deadline a job still running is the limit, not waited for",
          outcome == "limit" and calls == 0, f"{outcome} {calls}")

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        failure = {"line": line, "exit": 1, "output": "met (failed)",
                   "show": "failed"}
        arm._finish_run(None, tree, {}, {"stop": threading.Event(), "started": []},
                        {"failed": ["crest/B"], "limit": [], "failure": failure})
        written = json.loads((tree / "run.json").read_text())
        check("run.json keeps the failure beside the failed job",
              written == {"failed_job": "crest/B", "failure": failure}, f"{written}")
        check("and the scorer still reads it as the job failed",
              scorer.run_record(tree) == (scorer.JOB_FAILED, "crest/B"),
              f"{scorer.run_record(tree)}")


def test_the_benchmark_arm_records_a_refused_resolve():
    print("\n#278: a propose --resolve that refuses leaves its reason beside the "
          "set, and the EC is built failed")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        prepared = _bench_arm_prepare(base)
        bad = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_HYDROGEN,
                                [[1, 6]], ("C", "[H][H]"))
        _bench_write_set(tree, "", bad, resolved=False)
        setfile = _bench_set(base, [_bench_arm_entry()])
        outcome = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        done = _bench_arm_run(repo, base, standins, outcome, base / "record",
                              "--entries", "S2", "--set", str(setfile), "--keep",
                              env=env)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-400:])
        refused = tree / "ec-1" / "set.refused"
        check("the refusal is written beside the set it could not write",
              refused.is_file() and refused.read_text().strip(), f"{refused}")
        lines = [json.loads(line) for line in outcome.read_text().splitlines()
                 if '"entry"' in line]
        check("the EC is built failed with the refusal as its reason",
              lines and lines[0]["verdict"] == "built failed"
              and "partners" in (lines[0].get("reason") or ""), f"{lines[:1]}")


def test_the_benchmark_given_product_dry_line():
    print("\n#280, #312: the given-product route enumerates the product's "
          "Candidates and plans the explore tiers with the map numbers removed")
    import re
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    done = _bench_arm(repo, "--given", "product", "--entries", "R1")
    line = _bench_plan_line(
        done.stdout, "orcamon propose partners/A partners/B --enumerate --product")
    check("the dry plan prints the --enumerate --product line for R1",
          bool(line), f"{(done.stdout + done.stderr)[-500:]}")
    check("the product has no atom-map number left in it",
          line and not re.search(r":\d+(?=[\]])", line), line)
    check("the three explore tiers are planned beside it",
          "--screen --solvent" in done.stdout
          and "--push --ceiling 250" in done.stdout
          and "--ts --top 10" in done.stdout, done.stdout[-600:])
    check("the mapped line is not planned", "--mapped" not in done.stdout,
          f"{[item for item in done.stdout.splitlines() if '--mapped' in item][:2]}")


def test_the_benchmark_given_product_records_a_refusal():
    print("\n#280: a --given product run whose propose refuses is built failed "
          "with the refusal as its reason")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "product-1"
        prepared = _bench_arm_prepare(base)
        entry = _bench_arm_entry()
        # A product of another formula: the enumeration refuses it before the
        # screen.
        entry["mapped"] = "[CH4:1].[CH4:2]>>[CH4:1].[NH3:2]"
        setfile = _bench_set(base, [entry])
        outcome = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        done = _bench_arm_run(repo, base, standins, outcome, base / "record",
                              "--entries", "S2", "--set", str(setfile),
                              "--given", "product", "--keep", env=env,
                              chain_experiment=False)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-500:])
        refused = tree / "set.refused"
        check("the refusal is written at the Reaction folder's root",
              refused.is_file() and refused.read_text().strip(), f"{refused}")
        lines = [json.loads(line) for line in outcome.read_text().splitlines()
                 if line.strip() and '"entry"' in line]
        check("the entry is built failed with the refusal as its reason, given "
              "the product, and no option",
              lines and lines[0]["verdict"] == "built failed"
              and "the product's formula" in (lines[0].get("reason") or "")
              and lines[0].get("given") == "product"
              and lines[0].get("option") is None, f"{lines[:1]}")


def test_the_benchmark_record_separates_the_given_product():
    print("\n#280: the record shows the given-product funnel and stages beside "
          "the headline's, each labelled, and counts an entry in its own route")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    atoms = [(1, "C", 0), (2, "O", 0), (3, "H", 0), (4, "H", 1)]
    entries = [
        _bench_entry("T1", atoms, [(1, 2, "kept"), (1, 3, "formed")],
                     smiles=("CO", "O"), forming=[[1, 3]]),
        _bench_entry("T2", atoms, [(1, 2, "kept"), (2, 3, "formed")],
                     smiles=("CO", "O"), forming=[[2, 3]]),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setfile = _bench_set(root, entries)
        outcomes = root / "outcomes.jsonl"
        lines = [
            {"arm": "procedure", "entry": "T1", "pair_key": "CO.O", "given": "set",
             "tree": str(root / "h1"), "verdict": "hit", "stage": "hit",
             "target": True, "wall_s": 1.0},
            {"arm": "procedure", "entry": "T2", "pair_key": "CO.O", "given": "set",
             "tree": str(root / "h2"), "verdict": "no barrier",
             "stage": "no barrier", "target": None, "wall_s": 1.0},
            {"arm": "procedure", "entry": "T1", "pair_key": "CO.O",
             "given": "product", "option": 1, "tree": str(root / "p1"),
             "verdict": "built failed", "stage": "built failed",
             "reason": "the product's smallest set forms no bond between the partners",
             "wall_s": 2.0},
            {"arm": "procedure", "entry": "T2", "pair_key": "CO.O",
             "given": "product", "option": 1, "tree": str(root / "p2"),
             "verdict": "hit", "stage": "hit", "target": True, "wall_s": 2.0},
        ]
        outcomes.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
        out = root / "out"
        done = _bench_cli(repo, "--benchmark", "--record", "--outcomes",
                          str(outcomes), "--set", str(setfile), "--out", str(out))
        check("the record is written", done.returncode == 0,
              (done.stdout + done.stderr)[-300:])
        data = json.loads((out / "record.json").read_text())
        headline = data["arms"]["procedure"]
        given = data["given_product"]
        check("the two funnels are separate and each labelled",
              headline["label"].startswith("the set route")
              and given["label"].startswith("the given-product route"),
              f"{headline.get('label')} / {given.get('label')}")
        check("the headline counts T1's hit and T2's no barrier, not the "
              "product outcomes",
              headline["funnel"]["hit"] == 1
              and headline["stages"]["hit"] == 1
              and headline["stages"]["no barrier"] == 1
              and headline["stages"]["built failed"] == 0,
              f"{headline}")
        check("the given-product counts T2's hit and T1's built failed only",
              given["funnel"]["hit"] == 1
              and given["stages"]["hit"] == 1
              and given["stages"]["built failed"] == 1
              and given["stages"]["no barrier"] == 0, f"{given}")
        text = (out / "record.md").read_text()
        check("the Markdown shows both sections, each labelled",
              "## The procedure arm" in text
              and "## The procedure arm, given the product" in text
              and "the given-product route" in text
              and "| hit | 1 |" in text, text[-900:])


def test_the_benchmark_procedure_arm_redoes_a_strayed_push_step_end_to_end():
    print("\n#284: on stand-ins, a push step that leaves the set is moved aside and "
          "redone once with those pairs held, and the chain goes on to its hit")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        prepared = _bench_arm_prepare(base)
        # The stand-in hands every redo of s3 this same output, in which B's
        # H8 has left its carbon (5) for A's H3. The redo already holds both
        # pairs, so only a new stray pair would move it aside again.
        strayed = _bench_pair_atoms(2.00)
        strayed[8] = ("H", 0.30, 0.0, 1.09)
        _bench_opt(prepared, "ec-1/push/s3", strayed, energy=-75.0 + 3 * 0.001)
        setfile = _bench_set(base, [_bench_arm_entry()])
        outcome = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        done = _bench_arm_run(repo, base, standins, outcome, base / "record",
                              "--entries", "S2", "--set", str(setfile), "--keep",
                              "--cores", "24", env=env)
        check("the run exits 0", done.returncode == 0, (done.stdout + done.stderr)[-600:])
        push = tree / "ec-1" / "push"
        check("the strayed step was moved aside once",
              (push / "s3-unheld-1").is_dir() and not (push / "s3-unheld-2").exists(),
              f"{sorted(path.name for path in push.iterdir()) if push.is_dir() else []}")
        later = (push / "s4" / "job.inp").read_text() if (push / "s4" / "job.inp").is_file() else ""
        check("the next step holds both pairs",
              "{ B 3 8 " in later and "{ B 5 8 " in later, later[:400])
        scored = [json.loads(line) for line in outcome.read_text().splitlines()
                  if line.strip() and json.loads(line).get("entry")]
        check("and the entry is still scored a hit",
              scored and scored[-1]["verdict"] == "hit", f"{scored[-1:]}")


def test_the_benchmark_procedure_arm_restores_a_refused_held_step():
    print("\n#284: a held redo ORCA refuses is moved aside and the unheld step "
          "moved back, so the chain goes on as the push without the guard would")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        prepared = _bench_arm_prepare(base)
        strayed = _bench_pair_atoms(2.00)
        strayed[8] = ("H", 0.30, 0.0, 1.09)
        _bench_opt(prepared, "ec-1/push/s3", strayed, energy=-75.0 + 3 * 0.001)
        setfile = _bench_set(base, [_bench_arm_entry()])
        outcome = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        # ORCA refuses any input that holds H3-H8, as GSTEP refuses holds it
        # cannot impose together.
        env["ORCAMON_TEST_FAIL_IF"] = "{ B 3 8 "
        done = _bench_arm_run(repo, base, standins, outcome, base / "record",
                              "--entries", "S2", "--set", str(setfile), "--keep",
                              "--cores", "24", env=env)
        check("the run exits 0", done.returncode == 0, (done.stdout + done.stderr)[-600:])
        push = tree / "ec-1" / "push"
        names = sorted(path.name for path in push.iterdir()) if push.is_dir() else []
        check("the refused redo is kept aside and the unheld step is back as s3",
              "s3-refused" in names and "s3-unheld-1" not in names and "s3" in names,
              f"{names}")
        later = (push / "s4" / "job.inp").read_text() if (push / "s4" / "job.inp").is_file() else ""
        check("the next step holds nothing outside the set",
              later != "" and "{ B 3 8 " not in later and "{ B 5 8 " not in later,
              later[:400])
        check("no job is recorded as failed", not (tree / "run.json").exists(),
              (tree / "run.json").read_text() if (tree / "run.json").exists() else "")
        scored = [json.loads(line) for line in outcome.read_text().splitlines()
                  if line.strip() and json.loads(line).get("entry")]
        check("and the entry is still scored a hit",
              scored and scored[-1]["verdict"] == "hit", f"{scored[-1:]}")


def test_the_benchmark_procedure_arm_hits_end_to_end():
    print("\n#263: one entry runs through the chain on stand-ins and is scored a hit")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        prepared = _bench_arm_prepare(base)
        setfile = _bench_set(base, [_bench_arm_entry()])
        outcome = base / "outcomes.jsonl"
        record = base / "record"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        done = _bench_arm_run(repo, base, standins, outcome, record,
                              "--entries", "S2", "--set", str(setfile), "--keep",
                              "--cores", "24", env=env)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-600:])
        lines = [json.loads(line) for line in outcome.read_text().splitlines()
                 if line.strip()]
        headers = [line["header"] for line in lines if "header" in line]
        scored = [line for line in lines if line.get("entry")]
        check("the store holds a hit with its wall time",
              scored and scored[0]["verdict"] == "hit"
              and scored[0].get("wall_s") is not None, f"{scored[:1]}")
        target_check = ("orcamon changes ec-1/aligned ec-1/target --against "
                        "ec-1/set.json")
        irc_check = ("orcamon changes ec-1/ts/RC ec-1/ts/PC --against "
                     "ec-1/set.json")
        check("the Target and IRC changes --against lines printed their match",
              any(line.startswith(target_check) and "match: the planned reaction"
                  in line for line in done.stdout.splitlines())
              and any(line.startswith(irc_check) and "match: the planned reaction"
                      in line for line in done.stdout.splitlines()),
              done.stdout[-800:])
        check("the header names the binaries, the cores and the limit",
              headers and headers[-1].get("orca") == "6.1.1"
              and headers[-1].get("xtb") == "6.7.1"
              and headers[-1].get("crest") == "3.0.2"
              and headers[-1].get("cores") == 24
              and headers[-1].get("limit_hours") == 12.0, f"{headers[-1:]}")
        data = json.loads((record / "record.json").read_text())
        check("the record reports one hit",
              data["arms"]["procedure"]["funnel"]["hit"] == 1
              and data["runs"] and data["runs"][0]["wall_s"] is not None,
              f"{data['arms']['procedure']['funnel']}")
        check("the chain wrote the push, the target, ts, its IRC and both "
              "endpoints",
              all((tree / job / "job.inp").is_file() for job in
                  ("ec-1/push/s1", "ec-1/push/s6", "ec-1/target", "ec-1/ts",
                   "ec-1/ts/irc", "ec-1/ts/RC", "ec-1/ts/PC")),
              f"{sorted(path.name for path in (tree / 'ec-1').iterdir())}")
        check("no target-constrained job is written",
              not (tree / "ec-1" / "target-constrained").exists(),
              f"{sorted(path.name for path in (tree / 'ec-1').iterdir())}")
        check("the record's header names the run's facts",
              data["header"]["ORCA"] == "6.1.1" and data["header"]["cores"] == 24,
              f"{data['header']}")
        check("the CREST version stops at the banner's comma",
              data["header"]["CREST"] == "3.0.2"
              and "- CREST: 3.0.2\n" in (record / "record.md").read_text(),
              f"{data['header']}")


def test_the_benchmark_procedure_arm_docks_again_without_the_topology_check():
    print("\n#297: a docking job DOCKER's topology check emptied is moved aside and "
          "docked again without it, and the chain goes on")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        prepared = _bench_arm_prepare(base)
        setfile = _bench_set(base, [_bench_arm_entry()])
        outcome = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        env["ORCAMON_TEST_TOPOLOGY"] = "ec"
        done = _bench_arm_run(repo, base, standins, outcome, base / "record",
                              "--entries", "S2", "--set", str(setfile), "--keep",
                              "--cores", "24", env=env)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-600:])
        check("the emptied docking job is moved aside, its input checked",
              (tree / "ec-topology" / "job.out").is_file()
              and "TOPOCHECK" not in (tree / "ec-topology" / "job.inp").read_text(),
              f"{sorted(path.name for path in tree.iterdir())}")
        check("and the docking job is written again without the check",
              "TOPOCHECK FALSE" in (tree / "ec" / "job.inp").read_text(),
              (tree / "ec" / "job.inp").read_text()[-300:])
        stored = _bench_stored(outcome)
        check("the chain goes on from it to its verdict, never job failed",
              stored and stored[-1]["verdict"] == "hit", f"{stored[-1:]}")

        # With the check off as well, a docking job that fails is the run's
        # failed job: the retry is made once.
        base2 = base / "again"
        base2.mkdir()
        standins = _bench_arm_standins(base2)
        tree = base2 / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        prepared = _bench_arm_prepare(base2)
        outcome = base2 / "outcomes.jsonl"
        env = _bench_arm_env(base2, base2 / "calls.log", tree, prepared)
        env["ORCAMON_TEST_TOPOLOGY"] = "ec"
        env["ORCAMON_TEST_FAIL_IF"] = "TOPOCHECK FALSE"
        done = _bench_arm_run(repo, base2, standins, outcome, base2 / "record",
                              "--entries", "S2", "--set", str(setfile), "--keep",
                              "--cores", "24", env=env)
        stored = _bench_stored(outcome)
        check("a retry that fails too ends the run as job failed at ec",
              stored and stored[-1]["verdict"] == "job failed"
              and stored[-1]["job"] == "ec", f"{stored[-1:]}")


def _bench_fallback_prepare(base, entry):
    """The stand-in's outputs with a push profile peaked at s4 and a passing
    fallback TS under `ec-1/push/ts`."""
    prepared = _bench_arm_prepare(base, entry=entry)
    atoms = _bench_pair_atoms(1.52)
    for step, energy in enumerate([-75.03, -75.02, -75.01, -74.99,
                                   -75.00, -75.01], 1):
        _bench_opt(prepared, f"ec-1/push/s{step}", atoms, energy=energy)
    pc = list(_bench_pair_atoms(1.52))
    pc[1], pc[2] = ("H", 0.0, 0.45, 0.0), ("H", 0.0, -0.45, 0.0)
    _bench_ts(prepared, "ec-1/push/ts", atoms, amplitudes=_BENCH_TS_MODE)
    (prepared / "ec-1" / "push" / "ts" / "job.hess").write_text(
        "$hessian\n  3\n  0.1 0.0 0.0\n  0.0 0.1 0.0\n  0.0 0.0 0.1\n$end\n")
    _bench_irc10(prepared, "ec-1/push/ts/irc",
                 (2.10, 2.00, 1.90, 1.80, 1.60, 1.40, 1.20, 1.00), pair=(0, 5))
    _bench_opt(prepared, "ec-1/push/ts/RC", _bench_pair_atoms(2.10))
    _bench_opt(prepared, "ec-1/push/ts/PC", pc)
    return prepared


def _bench_stored(outcomes):
    import json
    from pathlib import Path

    if not Path(outcomes).is_file():
        return []
    return [json.loads(line) for line in Path(outcomes).read_text().splitlines()
            if '"entry"' in line]


def test_the_benchmark_procedure_arm_takes_the_push_fallback():
    print("\n#289: a failed NEB-TS reaches hit through ec-1/push/ts, and a push "
          "profile highest at sN ends no barrier, neither recording a failed job")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        entry = _bench_arm_entry()
        prepared = _bench_fallback_prepare(base, entry)
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        outcomes = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared,
                             fail="ec-1/ts")
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2", "--set",
                              str(_bench_set(base, [entry])), "--keep", env=env)
        stored = _bench_stored(outcomes)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-500:])
        check("a failed NEB-TS reaches hit through the fallback TS",
              stored and stored[-1]["verdict"] == "hit"
              and stored[-1].get("ts") == "ec-1/push/ts", f"{stored[-1:]}")
        check("the fallback TS job is written", (tree / "ec-1" / "push" / "ts"
                                                 / "job.inp").is_file(),
              f"{sorted(path.name for path in (tree / 'ec-1').iterdir())}")
        check("the failed NEB-TS is not recorded as a failed job",
              not (tree / "run.json").is_file(), f"{base}")

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        entry = _bench_arm_entry()
        prepared = _bench_arm_prepare(base, entry=entry)
        atoms = _bench_pair_atoms(1.52)
        for step, energy in enumerate([-75.01, -75.02, -75.03, -75.04,
                                       -75.05, -75.06], 1):
            _bench_opt(prepared, f"ec-1/push/s{step}", atoms, energy=energy)
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        outcomes = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared,
                             fail="ec-1/ts")
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2", "--set",
                              str(_bench_set(base, [entry])), "--keep", env=env)
        stored = _bench_stored(outcomes)
        check("a push profile highest at sN ends no barrier",
              done.returncode == 0 and stored and stored[-1]["verdict"]
              == "no barrier" and "push" in (stored[-1].get("reason") or ""),
              f"{stored[-1:]}")
        check("and writes no fallback TS", not (tree / "ec-1" / "push" / "ts"
                                                / "job.inp").is_file(),
              f"{sorted((tree / 'ec-1').iterdir()) if (tree / 'ec-1').is_dir() else base}")
        check("nor a failed job", not (tree / "run.json").is_file(), f"{base}")

    # A real OptTS fails minutes in, so `wait` sees it, not `run`: the NEB-TS
    # and the fallback TS both fail after `run`'s settle window here.
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        entry = _bench_arm_entry()
        prepared = _bench_fallback_prepare(base, entry)
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        outcomes = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        env["ORCAMON_TEST_LATE_FAIL"] = "ec-1/ts,ec-1/push/ts"
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2", "--set",
                              str(_bench_set(base, [entry])), "--keep", env=env)
        stored = _bench_stored(outcomes)
        check("a fallback TS that fails after the settle window is gate failed",
              done.returncode == 0 and stored
              and stored[-1]["verdict"] == "gate failed", f"{stored[-1:]}")
        check("and neither TS is recorded as a failed job",
              not (tree / "run.json").is_file(),
              (tree / "run.json").read_text() if (tree / "run.json").is_file() else "")


def test_the_benchmark_procedure_arm_reports_a_revert_for_every_set_size():
    print("\n#289: a reverted Target complex whose push has no interior maximum "
          "ends no stable product for a one-bond and a two-bond set alike")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        for formed, name in ((1, "one"), (2, "two")):
            entry = _bench_pair_entry("S2", _BENCH_METHANE, _BENCH_METHANE,
                                      [[1, 6]][:1] + ([[2, 6]] if formed == 2 else []),
                                      ("C", "C"))
            prepared = _bench_arm_prepare(base / name, entry=entry)
            # The Target complex is the Aligned EC's own geometry: reverted.
            _bench_opt(prepared, "ec-1/target", _bench_pair_atoms(2.00))
            # A monotone profile: its highest energy is S or s6.
            for step, energy in enumerate([-75.01, -75.02, -75.03, -75.04,
                                           -75.05, -75.06], 1):
                _bench_opt(prepared, f"ec-1/push/s{step}", _bench_pair_atoms(1.52),
                           energy=energy)
            tree = (base / name / "scratch" / "orcamon-scenarios" / "benchmark"
                    / "runs" / "run-1")
            outcomes = base / name / "outcomes.jsonl"
            env = _bench_arm_env(base / name, base / name / "calls.log", tree,
                                 prepared)
            done = _bench_arm_run(repo, base / name, standins, outcomes,
                                  base / name / "record", "--entries", "S2",
                                  "--set", str(_bench_set(base / name, [entry])),
                                  "--keep", env=env)
            stored = _bench_stored(outcomes)
            check(f"the {name}-bond run exits 0", done.returncode == 0,
                  (done.stdout + done.stderr)[-500:])
            check(f"a reverted {name}-bond Target complex is no stable product",
                  stored and stored[-1]["verdict"] == "no stable product",
                  f"{stored[-1:]}")
            check(f"and the {name}-bond run writes no failed job",
                  not (tree / "run.json").is_file(), f"{base / name}")
            check(f"nor a fallback TS or a NEB-TS for the {name}-bond set",
                  not (tree / "ec-1" / "push" / "ts" / "job.inp").is_file()
                  and not (tree / "ec-1" / "ts").exists(), f"{base / name}")


def test_the_benchmark_procedure_arm_takes_the_fallback_after_a_revert():
    print("\n#284: a reverted Target complex whose push peaks inside goes to the "
          "push fallback, and its TS can reach hit")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        entry = _bench_arm_entry()
        prepared = _bench_fallback_prepare(base, entry)
        # The Target complex is the Aligned EC's own geometry: reverted.
        _bench_opt(prepared, "ec-1/target", _bench_pair_atoms(2.00))
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        outcomes = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2", "--set",
                              str(_bench_set(base, [entry])), "--keep", env=env)
        stored = _bench_stored(outcomes)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-500:])
        check("a reverted Target complex reaches hit through the fallback TS",
              stored and stored[-1]["verdict"] == "hit"
              and stored[-1].get("ts") == "ec-1/push/ts", f"{stored[-1:]}")
        check("the fallback starts from the push's peak, s4",
              "ec-1/push/s4" in (tree / "ec-1" / "push" / "ts" / "job.inp").read_text()
              if (tree / "ec-1" / "push" / "ts" / "job.inp").is_file() else False,
              f"{sorted(path.name for path in (tree / 'ec-1').iterdir())}"
              if (tree / "ec-1").is_dir() else f"{base}")
        check("no NEB-TS is written without a product end",
              not (tree / "ec-1" / "ts").exists(),
              f"{sorted(path.name for path in (tree / 'ec-1').iterdir())}"
              if (tree / "ec-1").is_dir() else f"{base}")
        check("and no failed job is recorded", not (tree / "run.json").is_file(),
              f"{base}")


def test_the_benchmark_procedure_arm_runs_neb_ts_after_a_revert_to_another_minimum():
    print("\n#284: a Target complex that reverted to another minimum is NEB-TS's "
          "product end, and a failed NEB-TS still goes to the push fallback")
    import tempfile
    from pathlib import Path

    from orcamon.core.geometry import read_xyz

    repo = Path(__file__).resolve().parents[1]
    for fail, name in ((None, "neb"), ("ec-1/ts", "fallback")):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            standins = _bench_arm_standins(base)
            entry = _bench_arm_entry()
            prepared = _bench_fallback_prepare(base, entry)
            # The Target complex formed C0-C5 but not H1-H2: a mismatch that
            # is not S.
            _bench_opt(prepared, "ec-1/target", _bench_pair_atoms(1.52))
            # The NEB-TS's IRC ends at that same minimum: another reaction.
            _bench_opt(prepared, "ec-1/ts/PC", _bench_pair_atoms(1.52))
            tree = (base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs"
                    / "run-1")
            outcomes = base / "outcomes.jsonl"
            env = _bench_arm_env(base, base / "calls.log", tree, prepared, fail=fail)
            done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                                  "--entries", "S2", "--set",
                                  str(_bench_set(base, [entry])), "--keep", env=env)
            stored = _bench_stored(outcomes)
            listed = (f"{sorted(path.name for path in (tree / 'ec-1').iterdir())}"
                      if (tree / "ec-1").is_dir() else f"{base}")
            check(f"the {name} run exits 0", done.returncode == 0,
                  (done.stdout + done.stderr)[-500:])
            end = read_xyz(tree / "ec-1" / "ts" / "product.xyz") \
                if (tree / "ec-1" / "ts" / "product.xyz").is_file() else None
            check(f"the {name} run writes a NEB-TS whose end is that minimum",
                  (tree / "ec-1" / "ts" / "job.inp").is_file() and end is not None
                  and round(end[5][1], 2) == 1.52, f"{end} {listed}")
            if fail is None:
                check("its passing TS's IRC, another reaction, goes on to the "
                      "fallback, which reaches hit",
                      stored and stored[-1]["verdict"] == "hit"
                      and stored[-1].get("ts") == "ec-1/push/ts", f"{stored[-1:]}")
            else:
                check("a failed NEB-TS to it reaches hit through the fallback TS",
                      stored and stored[-1]["verdict"] == "hit"
                      and stored[-1].get("ts") == "ec-1/push/ts", f"{stored[-1:]}")
            check(f"and the {name} run records no failed job",
                  not (tree / "run.json").is_file(), f"{base}")


def test_the_benchmark_procedure_arm_takes_the_fallback_after_another_reaction():
    print("\n#294: a NEB-TS whose IRC is another reaction goes on to the push "
          "fallback, which can reach hit, also when an endpoint keeps a soft "
          "mode; with no interior push maximum it stops")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    for peaked, soft, name in ((True, False, "peaked"), (True, True, "soft"),
                               (False, False, "monotone")):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            standins = _bench_arm_standins(base)
            entry = _bench_arm_entry()
            prepared = _bench_fallback_prepare(base, entry)
            if not peaked:
                for step, energy in enumerate([-75.01, -75.02, -75.03, -75.04,
                                               -75.05, -75.06], 1):
                    _bench_opt(prepared, f"ec-1/push/s{step}",
                               _bench_pair_atoms(1.52), energy=energy)
            # The Target complex matched, but the NEB-TS's IRC ends where
            # C0-C5 formed and H1-H2 did not: another reaction.
            pc = _bench_pair_atoms(1.52)
            if soft:
                # The PC and its displaced retry keep a -30 cm-1 mode: the
                # retry is taken as a minimum, and its note is the pass's
                # only line.
                values = [0.0] * 6 + [-30.0] + [30.0 + index for index
                                                in range(3 * len(pc) - 7)]
                _bench_opt(prepared, "ec-1/ts/PC", pc, values=values,
                           modes=_BENCH_TS_MODE)
                _bench_opt(prepared, "ec-1/ts/PC-2", pc, values=values,
                           modes=_BENCH_TS_MODE)
                # An Opt Freq endpoint writes its Hessian, which the displaced
                # retry starts from (#297).
                (prepared / "ec-1" / "ts" / "PC" / "job.hess").write_text(
                    "$hessian\n  3\n  0.1 0.0 0.0\n  0.0 0.1 0.0\n  0.0 0.0 0.1\n$end\n")
            else:
                _bench_opt(prepared, "ec-1/ts/PC", pc)
            tree = (base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs"
                    / "run-1")
            outcomes = base / "outcomes.jsonl"
            env = _bench_arm_env(base, base / "calls.log", tree, prepared)
            done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                                  "--entries", "S2", "--set",
                                  str(_bench_set(base, [entry])), "--keep", env=env)
            stored = _bench_stored(outcomes)
            listed = (f"{sorted(path.name for path in (tree / 'ec-1').iterdir())}"
                      if (tree / "ec-1").is_dir() else f"{base}")
            check(f"the {name} run exits 0", done.returncode == 0,
                  (done.stdout + done.stderr)[-500:])
            fallback = (tree / "ec-1" / "push" / "ts" / "job.inp").is_file()
            if peaked:
                check("the push's peak reaches hit through the fallback TS",
                      stored and stored[-1]["verdict"] == "hit"
                      and stored[-1].get("ts") == "ec-1/push/ts", f"{stored[-1:]}")
                check("and the fallback starts from s4",
                      fallback and "ec-1/push/s4" in (tree / "ec-1" / "push" / "ts"
                                                      / "job.inp").read_text(),
                      listed)
            else:
                check("a monotone push leaves another reaction through ec-1/ts",
                      stored and stored[-1]["verdict"] == "another reaction"
                      and stored[-1].get("ts") == "ec-1/ts", f"{stored[-1:]}")
                check("and writes no fallback TS", not fallback, listed)
            check(f"and the {name} run records no failed job",
                  not (tree / "run.json").is_file(), f"{base}")


def test_the_benchmark_procedure_arm_takes_the_push_peak_as_its_ts_guess_on_request():
    print("\n#294, #312: --peak-guess gives the NEB-TS the push's peak as its TS "
          "guess, and the record's driver says so; the shipped given-set line's "
          "NEB-TS has none")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        entry = _bench_arm_entry()
        prepared = _bench_fallback_prepare(base, entry)
        tree = (base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs"
                / "run-1")
        outcomes = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2", "--set",
                              str(_bench_set(base, [entry])), "--keep",
                              env=env, chain_experiment=True)
        check("the asked run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-500:])
        neb = tree / "ec-1" / "ts" / "job.inp"
        text = neb.read_text() if neb.is_file() else ""
        header = next((json.loads(line)["header"] for line
                       in outcomes.read_text().splitlines()
                       if '"header"' in line), {}) if outcomes.is_file() else {}
        guessed = 'TS "tsguess.xyz"' in text
        guess = tree / "ec-1" / "ts" / "tsguess.xyz"
        peak = tree / "ec-1" / "push" / "s4" / "job.xyz"
        check("the NEB-TS draft names the TS guess", guessed, text)
        check("and the guess is the peak's geometry, s4",
              guess.is_file() and peak.is_file()
              and _bench_geometry(guess) == _bench_geometry(peak),
              f"{base}")
        check("and the record's driver names the guess",
              "push's peak" in header.get("driver", ""), f"{header}")

    # The shipped line runs the same chain through explore, with no guess.
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        hit = _bench_explore_hit_entry()
        prepared = _bench_explore_prepared(base, ranks=(1,))
        screen = _screen_standin(base, _bench_screen_results())
        tree = (base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs"
                / "run-1")
        outcomes = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        env["FAKE_XTB_RESULTS"] = str(base / "results.json")
        env["FAKE_XTB_CALLS"] = str(base / "screen-calls.log")
        done = _bench_arm_run(repo, base, {**standins, "xtb": screen}, outcomes,
                              base / "record", "--entries", "S2", "--set",
                              str(_bench_set(base, [hit])), "--keep", env=env,
                              chain_experiment=False)
        check("the plain run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-500:])
        neb = tree / "c1" / "ec-1" / "ts" / "job.inp"
        text = neb.read_text() if neb.is_file() else ""
        header = next((json.loads(line)["header"] for line
                       in outcomes.read_text().splitlines()
                       if '"header"' in line), {}) if outcomes.is_file() else {}
        check("the plain NEB-TS draft has no TS guess",
              neb.is_file() and 'TS "tsguess.xyz"' not in text, text[-400:])
        check("and the plain driver is the arm's own",
              header.get("driver") == "the procedure arm (no model)", f"{header}")


def test_the_benchmark_procedure_arm_labels_a_development_line_on_request():
    print("\n#297: --development labels the record a development line, for a set "
          "whose results were looked at before the run")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        entry = _bench_arm_entry()
        prepared = _bench_fallback_prepare(base, entry)
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        done = _bench_arm_run(repo, base, standins, base / "outcomes.jsonl",
                              base / "record", "--entries", "S2", "--set",
                              str(_bench_set(base, [entry])), "--development", env=env)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-500:])
        record = base / "record" / "record.md"
        text = record.read_text() if record.is_file() else ""
        check("the record's header labels it a development line",
              "- line: a development line: the set's results were looked at before "
              "this run" in text, text[:800])


def test_the_benchmark_procedure_arm_retries_an_endpoint_without_frequencies():
    print("\n#294: an endpoint that stopped at its iteration limit, with no "
          "frequencies, is re-optimised once with its own Hessian")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    for converges, name in ((True, "converged"), (False, "stalled")):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            standins = _bench_arm_standins(base)
            entry = _bench_arm_entry()
            prepared = _bench_arm_prepare(base, entry=entry)
            pc = list(_bench_pair_atoms(1.52))
            pc[1], pc[2] = ("H", 0.0, 0.45, 0.0), ("H", 0.0, -0.45, 0.0)
            # The PC's optimisation ends with no frequency block, as one that
            # reached its MaxIter does.
            job = _bench_job(prepared, "ec-1/ts/PC", "! XTB Opt Freq", pc)
            (job / "job.out").write_text(_bench_out(pc))
            if converges:
                _bench_opt(prepared, "ec-1/ts/PC-2", pc)
            else:
                job = _bench_job(prepared, "ec-1/ts/PC-2", "! XTB Opt Freq", pc)
                (job / "job.out").write_text(_bench_out(pc))
            tree = (base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs"
                    / "run-1")
            outcomes = base / "outcomes.jsonl"
            env = _bench_arm_env(base, base / "calls.log", tree, prepared)
            done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                                  "--entries", "S2", "--set",
                                  str(_bench_set(base, [entry])), "--keep", env=env)
            stored = _bench_stored(outcomes)
            retry = tree / "ec-1" / "ts" / "PC-2" / "job.inp"
            check(f"the {name} run exits 0", done.returncode == 0,
                  (done.stdout + done.stderr)[-500:])
            check(f"the {name} run writes the retry without the TS's Hessian",
                  retry.is_file() and "InHess" not in retry.read_text()
                  and "MaxIter 400" in retry.read_text(),
                  retry.read_text() if retry.is_file() else f"{base}")
            if converges:
                check("a retry with frequencies reaches hit",
                      stored and stored[-1]["verdict"] == "hit", f"{stored[-1:]}")
            else:
                check("a retry with no frequencies either is endpoints failed",
                      stored and stored[-1]["verdict"] == "endpoints failed",
                      f"{stored[-1:]}")


def test_the_benchmark_procedure_arm_writes_a_constraint_free_neb_ts():
    print("\n#284: a NEB-TS from the constrained Aligned EC carries no Constraints "
          "group, which ORCA refuses in an NEB")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        entry = _bench_arm_entry()
        prepared = _bench_arm_prepare(base, entry=entry)
        # The free Aligned EC drifted: C0-C5 at 4.00 A, past the covalent sum
        # + 2.0 A, so S is ec-1/aligned-constrained.
        _bench_opt(prepared, "ec-1/aligned", _bench_pair_atoms(4.00))
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        outcomes = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2", "--set",
                              str(_bench_set(base, [entry])), "--keep", env=env)
        stored = _bench_stored(outcomes)
        source = tree / "ec-1" / "aligned-constrained" / "job.inp"
        neb = tree / "ec-1" / "ts" / "job.inp"
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-500:])
        check("S is the constrained Aligned EC, whose input holds Constraints",
              source.is_file() and "Constraints" in source.read_text()
              and "ec-1/aligned-constrained" in (neb.read_text() if neb.is_file()
                                                 else ""),
              neb.read_text() if neb.is_file() else f"{base}")
        check("the NEB-TS input holds no Constraints group",
              neb.is_file() and "Constraints" not in neb.read_text()
              and "NEB-TS" in neb.read_text(),
              neb.read_text() if neb.is_file() else f"{base}")
        check("and the chain reaches hit through the NEB-TS",
              stored and stored[-1]["verdict"] == "hit"
              and stored[-1].get("ts") == "ec-1/ts", f"{stored[-1:]}")


def test_the_benchmark_procedure_arm_resumes():
    print("\n#263: a finished run is not scored again, and only the unfinished "
          "one starts")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        prepared = _bench_arm_prepare(base)
        outcomes = base / "outcomes.jsonl"
        log = base / "calls.log"
        root = base / "scratch" / "orcamon-scenarios" / "benchmark"
        entry = _bench_arm_entry()
        second = _bench_pair_entry("S4", _BENCH_METHANE, _BENCH_HYDROGEN,
                                   [[2, 6]], ("C", "[H][H]"))
        setfile = _bench_set(base, [entry, second])
        env = _bench_arm_env(base, log, root / "runs" / "run-1", prepared,
                             fail="ec-1/target")
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2,S4", "--set", str(setfile),
                              "--keep", env=env)
        check("the first invocation stores both runs", done.returncode == 0
              and len([line for line in outcomes.read_text().splitlines()
                       if '"entry"' in line]) == 2,
              (done.stdout + done.stderr)[-400:])
        log.write_text("")
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2,S4", "--set", str(setfile),
                              "--keep", env=env)
        check("a rerun starts no stand-in and says each run is finished",
              done.returncode == 0 and log.read_text() == ""
              and done.stdout.count("finished, not scored again") == 2,
              f"{done.stdout[-400:]} / {log.read_text()[:100]}")

        # One run already in the store: only the other starts.
        lines = [json.loads(line) for line in outcomes.read_text().splitlines()
                 if line.strip()]
        first = next(line for line in lines if line.get("entry") == "S2")
        outcomes.write_text(json.dumps(first) + "\n")
        log.write_text("")
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2,S4", "--set", str(setfile),
                              "--keep", env=env)
        check("a store holding one run starts only the other",
              done.returncode == 0 and log.read_text() != ""
              and done.stdout.count("finished, not scored again") == 1,
              f"{done.stdout[-400:]} / {log.read_text()[:100]}")


def test_the_benchmark_procedure_arm_is_interrupted():
    print("\n#263: SIGTERM stores no outcome, stops what it started, and a "
          "rerun starts the run again")
    import os
    import signal
    import subprocess
    import sys
    import tempfile
    import time
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        prepared = _bench_arm_prepare(base)
        outcomes = base / "outcomes.jsonl"
        pidfile = base / "orca.pid"
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        setfile = _bench_set(base, [_bench_arm_entry()])
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        env["ORCAMON_TEST_SLEEP"] = "1"
        env["ORCAMON_TEST_PIDFILE"] = str(pidfile)
        env["TMPDIR"] = str(base / "scratch")
        (base / "scratch").mkdir(parents=True, exist_ok=True)
        process = subprocess.Popen(
            [sys.executable, str(repo / "docs" / "skill-evals" / "run.py"),
             "--benchmark", "--arm", "procedure", "--entries", "S2",
             "--set", str(setfile),
             "--orca", str(standins["orca"]), "--xtb", str(standins["xtb"]),
             "--crest", str(standins["crest"]), "--outcomes", str(outcomes),
             "--out", str(base / "record"), "--keep", "--peak-guess"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        deadline = time.time() + 60
        while time.time() < deadline and not (pidfile.is_file()
                                              and pidfile.read_text().strip()):
            time.sleep(0.2)
        process.send_signal(signal.SIGTERM)
        try:
            process.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
        check("the interrupted run stores no outcome",
              not outcomes.exists()
              or not [line for line in outcomes.read_text().splitlines()
                      if '"entry"' in line], f"{outcomes.read_text() if outcomes.exists() else ''}")
        pid = int(pidfile.read_text()) if pidfile.is_file() else None
        alive = False
        if pid:
            try:
                os.kill(pid, 0)
                alive = True
            except OSError:
                alive = False
        check("the run stopped the job it had started", pid is not None and not alive,
              f"pid {pid} alive {alive}")

        # The rerun starts the run again, on stand-ins that finish at once.
        env.pop("ORCAMON_TEST_SLEEP")
        env.pop("ORCAMON_TEST_PIDFILE")
        log = base / "again.log"
        env["ORCAMON_TEST_CALLS"] = str(log)
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2", "--set", str(setfile),
                              "--keep", env=env)
        check("a rerun starts the run again", done.returncode == 0
              and log.exists() and log.read_text() != "",
              (done.stdout + done.stderr)[-400:])


def test_the_runner_works_under_the_suites_own_tmpdir():
    print("\n#266: a runner the suite starts puts its scratch root in the suite's "
          "own TMPDIR")
    import subprocess
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    private = os.environ.get("ORCAMON_SUITE_TMPDIR")
    done = subprocess.run(
        [sys.executable, "-c",
         "import sys; sys.path.insert(0, sys.argv[1]); import run; print(run.SCRATCH)",
         str(repo / "docs" / "skill-evals")],
        capture_output=True, text=True, timeout=120)
    scratch = done.stdout.strip()
    check("the scratch root is under the suite's private TMPDIR",
          bool(private) and done.returncode == 0
          and scratch == str(Path(private) / "orcamon-scenarios"),
          f"{scratch!r} under {private!r} {done.stderr[-200:]}")


def test_the_benchmark_procedure_arm_is_isolated():
    print("\n#263: a run leaves no tree, no worktree, and no change in the checkout")
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    before = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"],
                            capture_output=True, text=True).stdout
    worktrees = subprocess.run(["git", "-C", str(repo), "worktree", "list"],
                               capture_output=True, text=True).stdout
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        prepared = _bench_arm_prepare(base)
        root = base / "scratch" / "orcamon-scenarios" / "benchmark"
        outcomes = root / "outcomes.jsonl"
        setfile = _bench_set(base, [_bench_arm_entry()])
        env = _bench_arm_env(base, base / "calls.log", root / "runs" / "run-1",
                             prepared, fail="ec-1/target")
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2", "--set", str(setfile), env=env)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-400:])
        left = sorted(path.name for path in root.iterdir()) if root.is_dir() else []
        check("only the outcome store is left under the scratch root",
              left == ["outcomes.jsonl"], f"{left}")
        after = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"],
                               capture_output=True, text=True).stdout
        check("the checkout is unchanged", before == after,
              f"{before[:200]} / {after[:200]}")
        now = subprocess.run(["git", "-C", str(repo), "worktree", "list"],
                             capture_output=True, text=True).stdout
        check("no arm worktree is left", bool(worktrees) and now == worktrees,
              f"{worktrees[-200:]} / {now[-200:]}")


def test_the_benchmark_procedure_arm_is_documented_and_freezes_orcamon():
    print("\n#263: the arm's flags are documented")
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    readme = (repo / "docs" / "skill-evals" / "README.md").read_text()
    for flag in ("`--orca`", "`--xtb`", "`--crest`", "`--wall-limit`"):
        check(f"the flag table names {flag}", flag in readme, readme[:200])


def _bench_agent_standins(base):
    """The stand-in binaries the arm is given, and the stand-in driver on
    PATH."""
    from pathlib import Path

    standins = _bench_arm_standins(base)
    bin_dir = Path(base) / "path-bin"
    driver = bin_dir / "claude"
    driver.write_text(_BENCH_AGENT_DRIVER)
    driver.chmod(0o755)
    standins["driver"] = driver
    return standins


def _bench_agent_env(base, calls, state, dump=None, mode="ask-once"):
    import os

    env = dict(os.environ)
    env["PATH"] = str(base / "path-bin") + os.pathsep + env.get("PATH", "")
    env["ORCAMON_TEST_DRIVER_CALLS"] = str(calls)
    env["ORCAMON_TEST_DRIVER_STATE"] = str(state)
    env["ORCAMON_TEST_DRIVER_MODE"] = mode
    env.pop("ORCAMON_TEST_DRIVER_ENV", None)
    env.pop("ORCAMON_TEST_DRIVER_COPY", None)
    if dump is not None:
        env["ORCAMON_TEST_DRIVER_ENV"] = str(dump)
    env.pop("ORCAMON_TEST_SLEEP", None)
    env.pop("ORCAMON_TEST_PIDFILE", None)
    env.pop("ORCAMON_TEST_FAIL", None)
    env.pop("ORCAMON_TEST_FAIL_IF", None)
    env.pop("ORCAMON_TEST_LATE_FAIL", None)
    return env


def _bench_agent_run(repo, base, standins, outcomes, out, *extra, env=None,
                     timeout=600):
    import os
    import subprocess
    import sys

    env = dict(env or os.environ)
    env["TMPDIR"] = str(base / "scratch")
    (base / "scratch").mkdir(parents=True, exist_ok=True)
    return subprocess.run(
        [sys.executable, str(repo / "docs" / "skill-evals" / "run.py"),
         "--benchmark", "--arm", "agent", "--driver", "claude",
         "--model", "claude-sonnet-5-5",
         "--orca", str(standins["orca"]), "--xtb", str(standins["xtb"]),
         "--crest", str(standins["crest"]),
         "--outcomes", str(outcomes), "--out", str(out),
         *extra],
        capture_output=True, text=True, timeout=timeout, env=env)


def _bench_agent_set(root, smiles=("C", "C")):
    """Three entries of one pair whose reference reactions differ: A forms
    the two carbons' bond (the tree's answer), B forms an H-C bond, and C
    also breaks an H-C bond."""
    a = _bench_pair_entry("A1", _BENCH_METHANE, _BENCH_METHANE, [[1, 6]], smiles)
    b = _bench_pair_entry("B1", _BENCH_METHANE, _BENCH_METHANE, [[2, 6]], smiles)
    c = _bench_pair_entry("C1", _BENCH_METHANE, _BENCH_METHANE, [[1, 6]], smiles)
    c["bonds"] = [bond for bond in c["bonds"] if bond["atoms"] != [1, 2]]
    c["bonds"] = c["bonds"] + [{"atoms": [1, 2], "state": "broken"}]
    return _bench_set(root, [a, b, c])


def _bench_agent_folder(tree, with_ts=True):
    """The reaction folder `reaction.md` has the agent write, with a passing
    TS whose C-C bond forms: the answer to entry A1."""
    from pathlib import Path

    tree = Path(tree)
    tree.mkdir(parents=True, exist_ok=True)
    folder = tree / "C-C"
    (folder / "partners").mkdir(parents=True, exist_ok=True)
    for name in ("A", "B"):
        code, out, err = _new_smiles_job(folder, "C", f"partners/{name}")
        if code != 0:
            raise AssertionError(f"new --smiles failed: {out} {err}")
    _bench_scan_job(folder, "ec-1/scan/coarse",
                    [-75.0] * 7 + [-74.9] + [-75.0] * 8, pair=(0, 5))
    _bench_write_set(folder, "ec-1", _bench_pair_entry(
        "A1", _BENCH_METHANE, _BENCH_METHANE, [[1, 6]], ("C", "C")))
    if not with_ts:
        return folder
    _bench_ts(folder, "ec-1/ts", _bench_pair_atoms(1.50), amplitudes=_BENCH_TS_MODE)
    _bench_opt(folder, "ec-1/ts/RC", _bench_pair_atoms(2.10))
    _bench_opt(folder, "ec-1/ts/PC", _bench_pair_atoms(1.52))
    return folder


def test_the_benchmark_agent_arm_prompts_the_pair():
    print("\n#264: the driver's one prompt names the two SMILES and nothing "
          "else")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_agent_standins(base)
        calls = base / "driver-calls.jsonl"
        setfile = _bench_agent_set(base, smiles=("C", "CO"))
        env = _bench_agent_env(base, calls, base / "state", mode="silent")
        done = _bench_agent_run(repo, base, standins, base / "outcomes.jsonl",
                                base / "record", "--pairs", "C.CO",
                                "--set", str(setfile), env=env)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-500:])
        calls_made = [json.loads(line) for line in calls.read_text().splitlines()]
        message = calls_made[0][-1] if calls_made else ""
        check("the prompt names both partners' SMILES",
              "C" in message and "CO" in message, message)
        lowered = message.lower()
        check("it says neither atom number, benchmark, product nor TS-tools",
              not any(word in lowered for word in ("benchmark", "product", "ts-tools"))
              and not any(character.isdigit() for character in message), message)


def test_the_benchmark_agent_arm_has_a_scripted_person():
    print("\n#264: a question gets the recommended yes in the same session, and "
          "the 40th answer ends the run")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_agent_standins(base)
        calls = base / "driver-calls.jsonl"
        setfile = _bench_agent_set(base)
        env = _bench_agent_env(base, calls, base / "state", mode="ask-once")
        outcomes = base / "outcomes.jsonl"
        done = _bench_agent_run(repo, base, standins, outcomes, base / "record",
                                "--pairs", "C.C", "--set", str(setfile), env=env)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-400:])
        made = [json.loads(line) for line in calls.read_text().splitlines()]
        check("the second message is yes, in the first session",
              len(made) == 2 and made[1][-1] == "yes"
              and "--resume" in made[1]
              and made[1][made[1].index("--resume") + 1] == "ses-1",
              f"{made}")
        line = json.loads(outcomes.read_text().splitlines()[-1])
        check("the outcome logs the question and its answer",
              line["questions"] == [{"question": "Shall I use the recommended "
                                                 "pair (option A is recommended)?",
                                     "answer": "yes"}]
              and line["end"] == "no question", f"{line}")

        calls.write_text("")
        (base / "state").unlink()
        env = _bench_agent_env(base, calls, base / "state", mode="always-ask")
        done = _bench_agent_run(repo, base, standins, base / "outcomes2.jsonl",
                                base / "record", "--pairs", "C.C",
                                "--set", str(setfile), env=env)
        made = calls.read_text().splitlines()
        line = json.loads((base / "outcomes2.jsonl").read_text()
                          .splitlines()[-1])
        check("41 questions end the run after the 40th answer",
              done.returncode == 0 and len(made) == 40
              and len(line["questions"]) == 40
              and line["end"] == "40 questions", f"{len(made)} {line.get('end')}")


def test_the_benchmark_agent_arm_scores_each_pair():
    print("\n#264: the folder is scored against every entry of the pair")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_agent_standins(base)
        setfile = _bench_agent_set(base)

        prepared = base / "prepared-hit"
        _bench_agent_folder(prepared, with_ts=True)
        env = _bench_agent_env(base, base / "calls.log", base / "state", mode="silent")
        env["ORCAMON_TEST_DRIVER_COPY"] = str(prepared)
        outcomes = base / "outcomes.jsonl"
        done = _bench_agent_run(repo, base, standins, outcomes, base / "record",
                                "--pairs", "C.C", "--set", str(setfile), env=env)
        line = json.loads(outcomes.read_text().splitlines()[-1])
        check("one passing TS matching A1 gives 1 of 3, naming A1",
              done.returncode == 0 and line["reached"] == ["A1"]
              and line["of"] == 3 and line["verdict"] == "hit", f"{line}")

        (base / "state").unlink()
        prepared2 = base / "prepared-no-ts"
        _bench_agent_folder(prepared2, with_ts=False)
        outcomes2 = base / "outcomes2.jsonl"
        env = _bench_agent_env(base, base / "calls2.log", base / "state2",
                               mode="silent")
        env["ORCAMON_TEST_DRIVER_COPY"] = str(prepared2)
        done = _bench_agent_run(repo, base, standins, outcomes2, base / "record2",
                                "--pairs", "C.C", "--set", str(setfile), env=env)
        line = json.loads(outcomes2.read_text().splitlines()[-1])
        check("a folder with no TS reaches 0 of 3 and says its stage",
              done.returncode == 0 and line["reached"] == [] and line["of"] == 3
              and line["verdict"] == "no barrier", f"{line}")

        outcomes3 = base / "outcomes3.jsonl"
        env = _bench_agent_env(base, base / "calls3.log", base / "state3",
                               mode="silent")
        done = _bench_agent_run(repo, base, standins, outcomes3, base / "record3",
                                "--pairs", "C.C", "--set", str(setfile), env=env)
        line = json.loads(outcomes3.read_text().splitlines()[-1])
        check("a working directory with no reaction folder is built failed",
              done.returncode == 0 and line["verdict"] == "built failed"
              and line["reason"] == "no reaction folder", f"{line}")


def test_the_benchmark_agent_arm_records_the_planned_set():
    print("\n#281: the agent arm reads the folder's set.json and records the set "
          "it planned and the entries it matches")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]

    def set_entry(entry_id, *extra_bonds):
        entry = _bench_pair_entry(entry_id, _BENCH_METHANE, _BENCH_METHANE,
                                  [[1, 6]], ("C", "C"))
        entry["bonds"] = entry["bonds"] + [
            {"atoms": list(pair), "state": state} for pair, state in extra_bonds]
        return entry

    def prepared_folder(name, set_document, schema=2):
        prepared = base / name
        folder = _bench_agent_folder(prepared, with_ts=True)
        if set_document is not None:
            _bench_write_set(folder, "", set_document, resolved=False)
            path = folder / "set.json"
            document = json.loads(path.read_text())
            document["schema"] = schema
            path.write_text(json.dumps(document))
        return prepared

    def run(name, folder):
        env = _bench_agent_env(base, base / f"calls-{name}.log",
                               base / f"state-{name}", mode="silent")
        env["ORCAMON_TEST_DRIVER_COPY"] = str(folder)
        outcomes = base / f"outcomes-{name}.jsonl"
        done = _bench_agent_run(repo, base, standins, outcomes,
                                base / f"record-{name}", "--pairs", "C.C",
                                "--set", str(setfile), env=env)
        lines = [json.loads(line) for line in outcomes.read_text().splitlines()
                 if line.strip() and '"pair_key"' in line]
        return done, (lines[-1] if lines else {})

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_agent_standins(base)
        setfile = _bench_agent_set(base)
        planned = set_entry("A1")
        done, line = run("plan", prepared_folder("plan", planned))
        check("a set.json planning A1's reaction gives planned_matches A1",
              done.returncode == 0 and line.get("planned_matches") == ["A1"],
              f"{(done.stdout + done.stderr)[-300:]} {line}")
        check("the planned set is element-labelled bonds with their kinds and "
              "partner labels, and its source kind",
              line.get("planned") == {
                  "changes": [{"kind": "formed",
                               "atoms": [{"element": "C", "partner": "A"},
                                         {"element": "C", "partner": "B"}]}],
                  "source": "mapped"}
              and line.get("planned_reason") is None, f"{line.get('planned')}")

        done, line = run("none", prepared_folder("none", None))
        check("a folder with no set.json gives planned and planned_matches null",
              done.returncode == 0 and line.get("planned") is None
              and line.get("planned_matches") is None, f"{line}")

        done, line = run("schema", prepared_folder("schema", planned, schema=1))
        check("a schema-1 set is unreadable: both keys null with the reason in "
              "the outcome, not a crash",
              done.returncode == 0 and line.get("planned") is None
              and line.get("planned_matches") is None
              and "schema 1 is unknown" in (line.get("planned_reason") or ""),
              f"{line}")

        done, line = run("other", prepared_folder(
            "other", set_entry("O1", ([1, 2], "broken"), ([6, 7], "broken"))))
        check("a set that plans a reaction no entry of the pair has gives []",
              done.returncode == 0 and line.get("planned_matches") == [],
              f"{line}")

        done, line = run("symmetry", prepared_folder(
            "symmetry", set_entry("S1", ([1, 3], "broken"))))
        check("a set whose broken bond is the other equivalent H still matches "
              "the entry",
              done.returncode == 0 and line.get("planned_matches") == ["C1"],
              f"{line}")


def test_the_benchmark_record_shows_the_planned_sets():
    print("\n#281: the record's agent section shows each pair's planned set, its "
          "source and matches, and the funnel's planned-reference row")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        setfile = _bench_agent_set(base)
        outcomes = base / "outcomes.jsonl"
        lines = [
            {"arm": "agent", "pair_key": "C.C", "tree": str(base / "a1"),
             "verdict": "hit", "stage": "hit", "reached": ["A1"], "of": 3,
             "wall_s": 1.0, "end": "no question", "questions": [],
             "planned": {"changes": [
                 {"kind": "formed",
                  "atoms": [{"element": "C", "partner": "A"},
                            {"element": "H", "partner": "B"}]},
                 {"kind": "broken",
                  "atoms": [{"element": "C", "partner": "B"},
                            {"element": "H", "partner": "B"}]}],
                 "source": "class"},
             "planned_matches": ["B1"], "planned_reason": None},
            {"arm": "agent", "pair_key": "CO.O", "tree": str(base / "a2"),
             "verdict": "built failed", "stage": "built failed",
             "reached": [], "of": 1, "wall_s": 1.0, "end": "no question",
             "questions": [], "planned": None, "planned_matches": None,
             "planned_reason": "set.json is not JSON"},
        ]
        outcomes.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
        out = base / "out"
        done = _bench_cli(repo, "--benchmark", "--record", "--outcomes",
                          str(outcomes), "--set", str(setfile), "--out", str(out))
        check("the record is written", done.returncode == 0,
              (done.stdout + done.stderr)[-300:])
        data = json.loads((out / "record.json").read_text())
        agent = data["arms"]["agent"]
        check("the record's agent section carries each pair's planned set, its "
              "source and matches",
              agent["planned"] == [
                  {"pair_key": "C.C", "planned": "forms C\u2013H \u00b7 "
                   "breaks C\u2013H", "source": "class",
                   "planned_matches": ["B1"], "reason": None},
                  {"pair_key": "CO.O", "planned": "none", "source": None,
                   "planned_matches": None,
                   "reason": "set.json is not JSON"}],
              f"{agent['planned']}")
        text = (out / "record.md").read_text()
        section = text.split("## The agent arm", 1)[1].split("### ", 1)[0]
        funnel_rows = [line.split("|")[1].strip() for line in section.splitlines()
                       if line.startswith("| ") and line.split("|")[1].strip()
                       not in ("funnel", "---")]
        check("the funnel has the planned-reference row between built and a "
              "passing TS",
              funnel_rows == ["reactant pairs", "built",
                              "a planned reference reaction", "a passing TS", "hit"]
              and agent["funnel"]["a planned reference reaction"] == 1
              and agent["funnel"]["built"] == 1, f"{funnel_rows} {agent['funnel']}")
        text = (out / "record.md").read_text()
        check("the Markdown shows the planned sets",
              "### The planned sets" in text
              and "| C.C | forms C\u2013H \u00b7 breaks C\u2013H | class | B1 |"
              in text, text[-900:])


def test_the_benchmark_record_shows_the_agents_questions_and_gap():
    print("\n#264: the record carries the agent's questions and the arms' gap")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        setfile = _bench_agent_set(base)
        outcomes = base / "outcomes.jsonl"
        lines = [
            {"arm": "procedure", "entry": "A1", "pair_key": "C.C",
             "reacting_pair": [0, 5], "tree": str(base / "r1"), "verdict": "hit",
             "stage": "hit", "ts": "ec-1/ts", "wall_s": 4.0},
            {"arm": "procedure", "entry": "B1", "pair_key": "C.C",
             "reacting_pair": [0, 5], "tree": str(base / "r2"), "verdict": "hit",
             "stage": "hit", "ts": "ec-1/ts", "wall_s": 5.0},
            {"arm": "procedure", "entry": "C1", "pair_key": "C.C",
             "reacting_pair": [0, 5], "tree": str(base / "r3"),
             "verdict": "gate failed", "stage": "gate failed", "ts": None,
             "wall_s": 6.0},
            {"arm": "agent", "entry": None, "pair_key": "C.C",
             "tree": str(base / "a1"), "verdict": "hit", "stage": "hit",
             "reached": ["A1"], "of": 3, "wall_s": 9.0,
             "questions": [{"question": "Which pair?", "answer": "yes"},
                           {"question": "Go on?", "answer": "yes"}],
             "end": "no question"},
        ]
        outcomes.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
        out = base / "out"
        _bench_cli(repo, "--benchmark", "--record", "--outcomes",
                   str(outcomes), "--set", str(setfile), "--out", str(out))
        record = _bench_json_file(out / "record.json") if (out / "record.json").is_file() else {}
        gap = {row["pair_key"]: row for row in record.get("gap") or []}
        check("the gap row says 2 procedure hits against 1 reached",
              gap.get("C.C") == {"pair_key": "C.C", "procedure_hits": 2,
                                 "agent_reached": 1}, f"{gap}")
        questions = {row["pair_key"]: row for row in record.get("questions") or []}
        check("the questions table names the run's questions and ended",
              questions.get("C.C") == {"pair_key": "C.C", "questions": 2,
                                       "end": "no question", "reached": 1,
                                       "of": 3}, f"{questions}")
        text = (out / "record.md").read_text() if (out / "record.md").is_file() else ""
        check("the Markdown carries the questions and the gap",
              "## The agent arm's questions" in text
              and "| C.C | 2 | no question | 1 of 3 |" in text
              and "| C.C | 2 | 1 |" in text, text[-600:])


def test_the_benchmark_agent_arm_refuses_and_resumes():
    print("\n#264: the agent arm refuses without binaries and skips a finished "
          "pair")
    import subprocess
    import sys
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_agent_standins(base)
        calls = base / "driver-calls.jsonl"
        setfile = _bench_agent_set(base)
        env = _bench_agent_env(base, calls, base / "state", mode="silent")
        for key in ("ORCAMON_ORCA", "ORCAMON_XTB", "ORCAMON_CREST"):
            env.pop(key, None)
        env["TMPDIR"] = str(base / "scratch")
        (base / "scratch").mkdir()
        refused = subprocess.run(
            [sys.executable, str(repo / "docs" / "skill-evals" / "run.py"),
             "--benchmark", "--arm", "agent", "--pairs", "C.C", "--set",
             str(setfile), "--outcomes", str(base / "o.jsonl"),
             "--out", str(base / "r")],
            capture_output=True, text=True, timeout=120, env=env)
        text = refused.stdout + refused.stderr
        check("it refuses, naming each missing binary",
              refused.returncode != 0 and all(name in text for name in
                                              ("ORCA", "xtb", "CREST")), text[-300:])
        check("it starts no driver", not calls.exists(), f"{base}")

        env = _bench_agent_env(base, calls, base / "state", mode="silent")
        outcomes = base / "outcomes.jsonl"
        done = _bench_agent_run(repo, base, standins, outcomes, base / "record",
                                "--pairs", "C.C", "--set", str(setfile), env=env)
        first = calls.read_text().count("\n") if calls.exists() else 0
        check("the first run starts the driver", done.returncode == 0 and first == 1,
              f"{first} {(done.stdout + done.stderr)[-300:]}")
        done = _bench_agent_run(repo, base, standins, outcomes, base / "record",
                                "--pairs", "C.C", "--set", str(setfile), env=env)
        second = calls.read_text().count("\n") if calls.exists() else 0
        check("a rerun starts no driver and says the pair is finished",
              done.returncode == 0 and second == first
              and "finished, not scored again" in done.stdout,
              f"{second} {done.stdout[-300:]}")


def test_the_benchmark_agent_arm_isolates_the_driver():
    print("\n#264: the driver gets the scratch home and no session variables")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_agent_standins(base)
        setfile = _bench_agent_set(base)
        dump = base / "driver-env.txt"
        env = _bench_agent_env(base, base / "calls.log", base / "state", dump=dump,
                               mode="silent")
        env["CLAUDECODE"] = "1"
        env["CLAUDE_CODE_ENTRYPOINT"] = "test"
        env["OPENCODE_SESSION"] = "test"
        done = _bench_agent_run(repo, base, standins, base / "outcomes.jsonl",
                                base / "record", "--pairs", "C.C",
                                "--set", str(setfile), env=env)
        keys = {}
        for line in dump.read_text().splitlines():
            key, _, value = line.partition("=")
            keys[key] = value
        check("the run exits 0 and the driver saw its environment",
              done.returncode == 0 and keys, (done.stdout + done.stderr)[-300:])
        inherited = [key for key in keys if key in (
            "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "OPENCODE_SESSION")]
        scratch_config = all(keys.get(key, "").startswith(str(base / "scratch"))
                             for key in ("CLAUDE_CONFIG_DIR", "OPENCODE_CONFIG_DIR")
                             if key in keys)
        check("no session variable of another agent is inherited",
              not inherited and scratch_config,
              f"{inherited} {keys.get('CLAUDE_CONFIG_DIR')} "
              f"{keys.get('OPENCODE_CONFIG_DIR')}")
        check("the driver's home and XDG directories are the scratch ones",
              keys.get("HOME", "").startswith(str(base / "scratch"))
              and keys.get("XDG_CACHE_HOME", "").startswith(str(base / "scratch"))
              and keys.get("XDG_CONFIG_HOME", "").startswith(str(base / "scratch")),
              f"{keys.get('HOME')} {keys.get('XDG_CACHE_HOME')}")


def test_the_benchmark_agent_arm_is_documented_and_freezes_orcamon():
    print("\n#264: the agent arm is documented")
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    readme = (repo / "docs" / "skill-evals" / "README.md").read_text()
    for phrase in ("`--pairs`", "arm agent", "deepseek/deepseek-flash"):
        check(f"the README names {phrase}", phrase in readme, readme[:200])


def _bench_plan_runs(text):
    """Each run's partners and dock line from a dry plan: {"line", "smiles"
    (A/B -> SMILES), "dock"}."""
    runs, current = [], None
    for line in text.splitlines():
        if line.startswith("# run "):
            current = {"line": line, "smiles": {}, "dock": ""}
            runs.append(current)
        elif current is not None and line.startswith("orcamon new --smiles"):
            current["smiles"][_bench_option(line, "--draft").split("/")[-1]] = \
                _bench_option(line, "--smiles")
        elif current is not None and line.startswith("orcamon dock"):
            current["dock"] = line
    return runs


def _bench_sites_rigidity(repo, smiles):
    """`sites --no-fukui`'s reading of each partner, built once per SMILES."""
    import json
    import subprocess
    import tempfile
    from pathlib import Path

    found = {}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        with _bench_orcamon_on_path(repo, root) as env:
            for index, text in enumerate(dict.fromkeys(smiles)):
                folder = root / f"draft-{index}"
                (folder / "partners").mkdir(parents=True)
                subprocess.run(["orcamon", "new", "--smiles", text, "--no-focus",
                                "--draft", "partners/A"], cwd=folder, env=env,
                               capture_output=True, text=True, timeout=180)
                shown = subprocess.run(["orcamon", "sites", "partners/A",
                                        "--no-fukui", "--json"], cwd=folder,
                                       env=env, capture_output=True, text=True,
                                       timeout=180)
                try:
                    found[text] = bool(json.loads(shown.stdout)["flexibility"]["rigid"])
                except (ValueError, KeyError):
                    found[text] = None
    return found


def test_the_benchmark_arm_docks_a_flexible_partner_from_its_crest_job():
    print("\n#265: a flexible partner docks from its CREST job, a rigid one from "
          "its draft, and a refused writer ends the run as job failed")
    import json
    import os
    import shlex
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _bench_pair_entry("S3", _BENCH_METHANE, _BENCH_BUTANE,
                                  [[1, 6]], ("C", "CCCC"))
        setfile = _bench_set(root, [entry])
        tree = root / "tree"
        tree.mkdir()
        _bench_crest(tree, "crest/B", 5)
        done = _bench_arm(repo, "--tree", str(tree), "--entries", "S3",
                          "--set", str(setfile), "--cores", "24")
        dock = _bench_plan_line(done.stdout, "orcamon dock")
        check("the flexible guest is docked from its CREST job",
              " crest/B " in f" {dock} " and " partners/B " not in f" {dock} ",
              f"{dock} / {(done.stdout + done.stderr)[-300:]}")
        with _bench_orcamon_on_path(repo, tree) as env:
            ran = subprocess.run(dock, shell=True, cwd=tree, env=env,
                                 capture_output=True, text=True, timeout=120)
        check("the arm's dock line runs as printed and prints EC atoms",
              ran.returncode == 0 and "EC atoms" in ran.stdout + ran.stderr,
              f"{ran.returncode} {ran.stdout[-300:]} {ran.stderr[-200:]}")

    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "scratch"
        scratch.mkdir()
        env = dict(os.environ)
        env["TMPDIR"] = str(scratch)
        done = _bench_arm(repo, "--cores", "24", "--peak-guess", env=env)
        check("the whole set's plan is printed", done.returncode == 0,
              (done.stdout + done.stderr)[-400:])
        runs = _bench_plan_runs(done.stdout)
        rigid = _bench_sites_rigidity(repo, [text for run in runs
                                             for text in run["smiles"].values()])
        problems, crest = [], 0
        for run in runs:
            if not run["dock"]:
                continue
            host, guest = shlex.split(run["dock"])[2:4]
            for job in (host, guest):
                folder, name = job.split("/")
                smiles = run["smiles"].get(name)
                if smiles is None or rigid.get(smiles) is None:
                    problems.append(f"{run['line']}: {job} has no sites reading")
                    continue
                if folder == "partners" and not rigid[smiles]:
                    problems.append(f"{run['line']}: flexible {name} docks from {job}")
                if folder == "crest" and rigid[smiles]:
                    problems.append(f"{run['line']}: rigid {name} docks from {job}")
                if folder == "crest":
                    crest += 1
        check("every dock line names the job sites' rigidity gives it", not problems,
              f"{problems[:4]}")
        check("a flexible partner docks from its CREST job", crest > 0, f"{crest}")

    done = _bench_arm(repo, "--entries", "R4", "--peak-guess")
    docks = [line for line in done.stdout.splitlines()
             if line.startswith("orcamon dock")]
    check("R4's rigid partners still dock from their drafts",
          docks and all(shlex.split(line)[2:4] == ["partners/A", "partners/B"]
                        for line in docks), f"{docks}")

    # The docker result the arm is given has one structure, while the guest's
    # five conformers request three ECs: `derive ec --point 1` is refused by
    # its handler, and the run names the job that line would have written.
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        prepared = _bench_arm_prepare(base)
        # The docking job kept no pose: its pose file carries a frame whose
        # comment names no Eopt, so every `--point` a guest number asks for is
        # not on the path and `derive` refuses the draft.
        (prepared / "ec" / "job.docker.struc1.all.optimized.xyz").write_text(
            _bench_frame(_bench_pair_atoms(2.00), "no Eopt here"))
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        tree.mkdir(parents=True, exist_ok=True)
        _bench_crest(tree, "crest/B", 5)
        setfile = _bench_set(base, [_bench_pair_entry(
            "S3", _BENCH_METHANE, _BENCH_BUTANE, [[1, 6]], ("C", "CCCC"))])
        outcomes = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S3", "--set", str(setfile),
                              "--keep", env=env)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-400:])
        stored = [json.loads(line) for line in outcomes.read_text().splitlines()
                  if '"entry"' in line]
        job = (stored[-1].get("job") if stored else "") or ""
        check("a refused writer ends the run as job failed, naming its draft",
              bool(stored) and stored[-1]["verdict"] == "job failed"
              and job.startswith("ec-") and job.endswith("/opt"),
              f"{stored[-1:]}")


def test_the_benchmark_runs_do_not_poison_each_other():
    print("\n#265: one run's failure or limit leaves every later run its own "
          "stop state")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]

    def entries(base):
        first = _bench_arm_entry()
        # The same prepared two-bond chain under another reactant pair, so the
        # two entries make two independent runs.
        second = _bench_arm_entry()
        second["id"] = "S3"
        second["smiles"] = ["C", "[CH4]"]
        second["pair_key"] = "C.[CH4]"
        return _bench_set(base, [first, second])

    def stored(outcomes):
        return [json.loads(line) for line in
                (Path(outcomes).read_text().splitlines() if Path(outcomes).is_file()
                 else []) if '"entry"' in line]

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        prepared = _bench_arm_prepare(base)
        root = base / "scratch" / "orcamon-scenarios" / "benchmark"
        # run-2's own prepared outputs and partner set, the same two-formed
        # chain under S3.
        import shutil
        shutil.copytree(prepared, root / "runs" / "run-2", dirs_exist_ok=True)
        _bench_write_set(root / "runs" / "run-2", "",
                         _bench_arm_entry(), resolved=False)
        outcomes = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", root / "runs" / "run-1",
                             prepared, fail="ec-1/target")
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2,S3", "--set", str(entries(base)),
                              "--keep", env=env)
        lines = stored(outcomes)
        check("the first run's failed scan is stored as job failed",
              done.returncode == 0 and len(lines) == 2
              and lines[0]["verdict"] == "job failed"
              and lines[0].get("job") == "ec-1/target", f"{lines}")
        check("the second, independent run is a hit", len(lines) == 2
              and lines[1]["verdict"] == "hit", f"{lines}")
        check("the second run writes no run.json",
              not (root / "runs" / "run-2" / "run.json").is_file(),
              f"{sorted((root / 'runs' / 'run-2').iterdir())}")

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        # A stand-in that sleeps only under the first run's tree: the first
        # run hits the wall limit, the second finds its tree already finished
        # and is scored from it.
        standins["orca"].write_text(_BENCH_ARM_STANDIN.replace(
            'if os.environ.get("ORCAMON_TEST_SLEEP"):',
            'if os.environ.get("ORCAMON_TEST_SLEEP_RUN") and '
            'os.environ["ORCAMON_TEST_SLEEP_RUN"] in os.getcwd():'))
        import shutil
        prepared = _bench_arm_prepare(base)
        root = base / "scratch" / "orcamon-scenarios" / "benchmark"
        second_tree = root / "runs" / "run-2"
        shutil.copytree(prepared, second_tree, dirs_exist_ok=True)
        _bench_write_set(second_tree, "", _bench_arm_entry(), resolved=False)
        outcomes = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", root / "runs" / "run-1",
                             prepared)
        env["ORCAMON_TEST_SLEEP_RUN"] = "/run-1/"
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2,S3", "--set", str(entries(base)),
                              "--wall-limit", "0.01", "--keep", env=env,
                              timeout=180)
        lines = stored(outcomes)
        check("the first run stops at the wall limit",
              done.returncode == 0 and len(lines) == 2
              and lines[0]["verdict"] == "limit", f"{lines}")
        check("the second run after a limit is a hit", len(lines) == 2
              and lines[1]["verdict"] == "hit", f"{lines}")
        check("the second run after a limit writes no run.json",
              not (root / "runs" / "run-2" / "run.json").is_file(),
              f"{sorted((root / 'runs' / 'run-2').iterdir())}")


def test_the_benchmark_score_tree_and_dry_leave_other_state():
    print("\n#265: --score-tree and --dry remove only their own directory")
    import subprocess
    import sys
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        prepared = _bench_arm_prepare(base)
        root = base / "scratch" / "orcamon-scenarios" / "benchmark"
        tree = root / "runs" / "run-1"
        setfile = _bench_set(base, [_bench_arm_entry()])
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        env["TMPDIR"] = str(base / "scratch")
        (base / "scratch").mkdir(parents=True, exist_ok=True)
        done = subprocess.run(
            [sys.executable, str(repo / "docs" / "skill-evals" / "run.py"),
             "--benchmark", "--arm", "procedure", "--entries", "S2",
             "--set", str(setfile), "--orca", str(standins["orca"]),
             "--xtb", str(standins["xtb"]), "--crest", str(standins["crest"]),
             "--out", str(base / "record"), "--keep", "--peak-guess"],
            capture_output=True, text=True, env=env, timeout=600)
        store = root / "outcomes.jsonl"
        check("the kept run leaves its tree and the default store",
              done.returncode == 0 and tree.is_dir() and store.is_file(),
              f"{(done.stdout + done.stderr)[-300:]}")
        done = subprocess.run(
            [sys.executable, str(repo / "docs" / "skill-evals" / "run.py"),
             "--benchmark", "--score-tree", str(tree), "--entry", "S2",
             "--set", str(setfile)],
            capture_output=True, text=True, env=env, timeout=600)
        check("--score-tree scores the kept tree a hit",
              done.returncode == 0 and "S2  hit" in done.stdout,
              f"{(done.stdout + done.stderr)[-300:]}")

        def left():
            children = sorted(root.iterdir()) if root.is_dir() else []
            return f"{tree.is_dir()} {store.is_file()} {children}"

        check("--score-tree leaves the kept tree and the default store",
              tree.is_dir() and store.is_file(), left())
        done = _bench_arm(repo, "--entries", "S2", "--set", str(setfile),
                          "--cores", "24", env=env)
        check("--dry leaves the kept tree and the default store",
              done.returncode == 0 and tree.is_dir() and store.is_file(), left())


def test_the_benchmark_record_counts_limits_and_failed_jobs():
    print("\n#265: the record counts limit and job failed, and the funnel reads "
          "the stage the scorer saw")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        outcomes = base / "outcomes.jsonl"
        lines = [
            {"arm": "procedure", "entry": "R1",
             "pair_key": "[BH2-]=[NH2+].[BH2-]=[NH2+]",
             "reacting_pair": [0, 5], "tree": str(base / "r1"),
             "verdict": "limit", "stage": "limit", "reached": "no barrier",
             "job": "ec", "wall_s": 1.0},
            {"arm": "procedure", "entry": "R2",
             "pair_key": "[BH2-]=[NH2+].[BH2-]=[NH2+]",
             "reacting_pair": [0, 5], "tree": str(base / "r2"),
             "verdict": "job failed", "stage": "job failed",
             "reached": "gate failed", "job": "ec-1/scan/coarse",
             "wall_s": 2.0},
        ]
        outcomes.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
        out = base / "out"
        done = _bench_cli(repo, "--benchmark", "--record", "--outcomes",
                          str(outcomes), "--out", str(out))
        check("the record is written", done.returncode == 0,
              (done.stdout + done.stderr)[-300:])
        data = json.loads((out / "record.json").read_text())
        stages = data["arms"]["procedure"]["stages"]
        funnel = data["arms"]["procedure"]["funnel"]
        check("the stage table gives limit and job failed a row each",
              stages.get("limit") == 1 and stages.get("job failed") == 1,
              f"{stages}")
        check("neither is counted as not run", stages.get("not run") == 57,
              f"{stages}")
        check("the funnel counts only the stage the scorer saw: built 2, a "
              "stable Target complex 0, a passing TS 0",
              funnel == {"in scope": 59, "built": 2, "a stable Target complex": 0,
                         "a passing TS": 0, "the reference's products": 0,
                         "hit": 0, "the level's answer": 0}, f"{funnel}")
        text = (out / "record.md").read_text()
        check("the Markdown carries both rows",
              "| limit | 1 |" in text and "| job failed | 1 |" in text,
              text[-400:])


def test_the_benchmark_cgr_tells_a_ring_from_two_rings():
    print("\n#284: the scorer's graph match tells bonded from unbonded pairs, so a "
          "six-ring is not two three-rings")
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    try:
        from benchmark import cgr
    finally:
        sys.path.pop(0)
    from orcamon.core import graph

    labels = ["C"] * 6
    ring = [(index, (index + 1) % 6) for index in range(6)]
    triangles = [(0, 1), (1, 2), (2, 0), (3, 4), (4, 5), (5, 3)]
    # Every atom has two C neighbours in both, so colour refinement alone
    # cannot tell them apart: only the bond check can.
    check("the scorer's product graphs of a six-ring and two three-rings differ",
          not cgr.isomorphic(cgr.product(labels, ring), cgr.product(labels, triangles)),
          "isomorphic")
    check("and a six-ring still matches itself renumbered",
          cgr.isomorphic(cgr.product(labels, ring),
                         cgr.product(labels, [(0, 2), (2, 4), (4, 1), (1, 3), (3, 5),
                                              (5, 0)])), "not isomorphic")
    check("the package's graph module refuses the same false match",
          graph.mapping(graph.graph(labels, [(i, j, "") for i, j in ring]),
                        graph.graph(labels, [(i, j, "") for i, j in triangles])) is None,
          "mapped")


def test_the_benchmark_resumes_by_pair_and_cgr_class():
    print("\n#276: a store keyed by (reactant pair, CGR class) skips exactly "
          "the runs that ran")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        prepared = _bench_arm_prepare(base)
        # Three entries of one reactant pair. E1 and E3 form one methane H
        # onto methanol's carbon, named by different hydrogens, so their
        # reference CGRs are isomorphic and they share a run; E2 forms a
        # different bond and gets its own.
        first = _bench_pair_entry("E1", _BENCH_METHANE, _BENCH_METHANOL,
                                  [[2, 6]], ("C", "CO"))
        second = _bench_pair_entry("E2", _BENCH_METHANE, _BENCH_METHANOL,
                                   [[2, 10]], ("C", "CO"))
        third = _bench_pair_entry("E3", _BENCH_METHANE, _BENCH_METHANOL,
                                  [[3, 6]], ("C", "CO"))
        setfile = _bench_set(base, [first, second, third])
        outcomes = base / "outcomes.jsonl"
        (base / "run-2").symlink_to(prepared)
        env = _bench_arm_env(base, base / "calls.log",
                             base / "scratch" / "orcamon-scenarios" / "benchmark"
                             / "runs" / "run-1", prepared)
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "E3", "--set", str(setfile),
                              "--keep", env=env)
        check("E3's run serves its CGR class, E1 and E3", done.returncode == 0
              and "# run 1: C + CO; serves E1 E3" in done.stdout,
              (done.stdout + done.stderr)[-500:])
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--set", str(setfile), "--keep", env=env)
        starts = [line for line in done.stdout.splitlines()
                  if line.startswith("# run ") and "; serves" in line]
        check("the full invocation skips the finished class and starts E2's run",
              done.returncode == 0
              and starts == ["# run 2: C + CO; serves E2"], f"{starts}")
        check("the run it skipped says so",
              done.stdout.count("finished, not scored again") == 1,
              done.stdout[-400:])


def test_the_benchmark_resumes_a_chain_cut_mid_run():
    print("\n#265: an interrupted chain's unfinished draft is run with --rerun, "
          "and a draft that cannot run is not scored")
    import json
    import signal
    import subprocess
    import sys
    import tempfile
    import time
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    standin = _BENCH_ARM_STANDIN.replace(
        'if os.environ.get("ORCAMON_TEST_SLEEP"):',
        'tree0 = os.environ.get("ORCAMON_TEST_TREE")\n'
        'if os.environ.get("ORCAMON_TEST_SLEEP_IN") and tree0 and '
        'os.path.relpath(os.getcwd(), tree0) == os.environ["ORCAMON_TEST_SLEEP_IN"]:')
    assert standin != _BENCH_ARM_STANDIN
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        standins["orca"].write_text(standin)
        prepared = _bench_arm_prepare(base)
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        setfile = _bench_set(base, [_bench_arm_entry()])
        outcomes = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        env["ORCAMON_TEST_SLEEP_IN"] = "ec-1/opt"
        env["TMPDIR"] = str(base / "scratch")
        (base / "scratch").mkdir(parents=True, exist_ok=True)
        process = subprocess.Popen(
            [sys.executable, str(repo / "docs" / "skill-evals" / "run.py"),
             "--benchmark", "--arm", "procedure", "--entries", "S2",
             "--set", str(setfile), "--orca", str(standins["orca"]),
             "--xtb", str(standins["xtb"]), "--crest", str(standins["crest"]),
             "--outcomes", str(outcomes), "--out", str(base / "record"), "--keep",
             "--peak-guess"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        deadline = time.time() + 120
        while time.time() < deadline and not (tree / "ec-1" / "opt" / "job.inp").is_file():
            time.sleep(0.2)
        time.sleep(3)
        process.send_signal(signal.SIGTERM)
        try:
            process.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
        check("the interrupted run left the chain's draft unfinished",
              (tree / "ec-1" / "opt" / "job.inp").is_file()
              and not [line for line in (outcomes.read_text().splitlines()
                                         if outcomes.is_file() else [])
                       if '"entry"' in line], f"{tree}")
        env.pop("ORCAMON_TEST_SLEEP_IN")
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2", "--set", str(setfile),
                              "--keep", env=env)
        stored = [json.loads(line) for line in outcomes.read_text().splitlines()
                  if '"entry"' in line]
        check("the rerun runs the draft with --rerun and stores a hit",
              done.returncode == 0 and stored and stored[-1]["verdict"] == "hit",
              f"{stored[-1:]} {(done.stdout + done.stderr)[-300:]}")
        check("the rerun writes no run.json", not (tree / "run.json").is_file(),
              f"{tree / 'run.json'}")

    # A draft whose input cannot be run at all: the rerun says so and stores
    # nothing, rather than a stage its tree never reached.
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        prepared = _bench_arm_prepare(base)
        tree = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
        tree.mkdir(parents=True, exist_ok=True)
        _bench_ec_job(tree)
        for side in ("a", "b"):
            _bench_job(tree, f"partners/{side}", "! XTB", _bench_pair_atoms(2.0)[:1])
        (tree / "ec-1" / "opt").mkdir(parents=True)
        (tree / "ec-1" / "opt" / "job.inp").write_text("! XTB Opt\n")
        setfile = _bench_set(base, [_bench_arm_entry()])
        outcomes = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2", "--set", str(setfile),
                              "--keep", env=env)
        stored = [json.loads(line) for line in outcomes.read_text().splitlines()
                  if '"entry"' in line] if outcomes.is_file() else []
        check("a draft it cannot run is named and not scored",
              done.returncode == 0 and "cannot run ec-1/opt" in done.stdout
              and stored == [], f"{stored} {(done.stdout + done.stderr)[-300:]}")


def _bench_processes_naming(path):
    """[(pid, command line)] of every running process whose command line
    names `path`."""
    from pathlib import Path

    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            line = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode(
                errors="replace")
        except OSError:
            continue
        if str(path) in line:
            found.append((int(entry.name), line.strip()))
    return found


def test_the_benchmark_cleans_and_resumes_an_interrupted_run():
    print("\n#257 re-review: a run cut by SIGTERM without --keep leaves no tree, "
          "and a kept one is resumed after the runs are renumbered")
    import json
    import os
    import signal
    import subprocess
    import sys
    import tempfile
    import time
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    standin = _BENCH_ARM_STANDIN.replace(
        'if os.environ.get("ORCAMON_TEST_SLEEP"):',
        'tree0 = os.environ.get("ORCAMON_TEST_TREE")\n'
        'if os.environ.get("ORCAMON_TEST_SLEEP_IN") and tree0 and '
        'os.path.relpath(os.getcwd(), tree0) == os.environ["ORCAMON_TEST_SLEEP_IN"]:')
    assert standin != _BENCH_ARM_STANDIN

    def interrupt(argv, env, draft):
        process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, env=env)
        deadline = time.time() + 120
        while time.time() < deadline and not draft.is_file():
            time.sleep(0.2)
        # The signal lands while the chain's thread waits on the job: the
        # wait is the process #269 found outliving the runner.
        while time.time() < deadline and not [
                line for _pid, line in _bench_processes_naming(env["TMPDIR"])
                if " wait ec-1/opt " in line]:
            time.sleep(0.2)
        time.sleep(1)
        process.send_signal(signal.SIGTERM)
        try:
            process.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()

    # SIGTERM while ec-1/opt runs, no --keep: the README promises every tree
    # is removed, also after a run stopped with SIGTERM.
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        standins["orca"].write_text(standin)
        prepared = _bench_arm_prepare(base)
        root = base / "scratch" / "orcamon-scenarios" / "benchmark"
        tree = root / "runs" / "run-1"
        setfile = _bench_set(base, [_bench_arm_entry()])
        outcomes = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        env["ORCAMON_TEST_SLEEP_IN"] = "ec-1/opt"
        env["TMPDIR"] = str(base / "scratch")
        (base / "scratch").mkdir(parents=True, exist_ok=True)
        interrupt([sys.executable, str(repo / "docs" / "skill-evals" / "run.py"),
                   "--benchmark", "--arm", "procedure", "--entries", "S2",
                   "--set", str(setfile), "--orca", str(standins["orca"]),
                   "--xtb", str(standins["xtb"]), "--crest", str(standins["crest"]),
                   "--outcomes", str(outcomes), "--out", str(base / "record"),
                   "--peak-guess"],
                  env, tree / "ec-1" / "opt" / "job.inp")
        left = sorted(str(path.relative_to(root)) for path in root.rglob("*")) \
            if root.exists() else []
        check("a run cut by SIGTERM without --keep leaves nothing under the root",
              not tree.exists() and left == [], f"{left[:8]}")
        # #269: a chain's `orcamon wait` runs in a worker thread, which the
        # signal never reaches; no observable but the process table shows
        # whether it outlived the runner. It is read the moment the runner
        # has exited: an orphaned wait often dies later on its own, at its
        # next poll, which would hide the leak.
        alive = _bench_processes_naming(base / "scratch")
        for pid, _line in alive:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        check("no process the run started outlives it, its waits included",
              alive == [], f"{alive[:3]}")

    # --entries E2 --keep, cut while ec-1/opt runs, makes E2 run 1; in the full
    # list E2 is run 2. The full --keep invocation resumes E2's own tree.
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_arm_standins(base)
        standins["orca"].write_text(standin)
        prepared = _bench_arm_prepare(base)
        runs = base / "scratch" / "orcamon-scenarios" / "benchmark" / "runs"
        for n in (2, 3):
            (base / f"run-{n}").symlink_to(prepared)
        e1 = _bench_pair_entry("E1", _BENCH_METHANE, _BENCH_METHANOL, [[2, 6]], ("C", "CO"))
        e2 = _bench_pair_entry("E2", _BENCH_METHANE, _BENCH_METHANOL, [[2, 7]], ("C", "CO"))
        setfile = _bench_set(base, [e1, e2])
        outcomes = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", runs / "run-1", prepared)
        env["ORCAMON_TEST_SLEEP_IN"] = "ec-1/opt"
        env["TMPDIR"] = str(base / "scratch")
        (base / "scratch").mkdir(parents=True, exist_ok=True)
        argv = [sys.executable, str(repo / "docs" / "skill-evals" / "run.py"),
                "--benchmark", "--arm", "procedure", "--set", str(setfile),
                "--orca", str(standins["orca"]), "--xtb", str(standins["xtb"]),
                "--crest", str(standins["crest"]), "--outcomes", str(outcomes),
                "--out", str(base / "record"), "--keep", "--peak-guess"]
        draft = runs / "run-1" / "ec-1" / "opt" / "job.inp"
        interrupt(argv + ["--entries", "E2"], env, draft)
        left = _bench_processes_naming(base / "scratch")
        for pid, _line in left:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        check("a kept run cut by SIGTERM leaves no process either", left == [],
              f"{left[:3]}")
        key = json.loads((runs / "run-1" / "run.key").read_text())
        stamp = draft.stat().st_mtime
        env.pop("ORCAMON_TEST_SLEEP_IN")
        done = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=900)
        moved = runs / "run-2" / "ec-1" / "opt"
        check("the full invocation runs E2 in run-2",
              done.returncode == 0 and json.loads((runs / "run-2" / "run.key").read_text())
              == key, f"{key} {(done.stdout + done.stderr)[-300:]}")
        check("run-2 holds E2's interrupted draft, run again with --rerun",
              (moved / "job.inp").is_file() and (moved / "job.inp").stat().st_mtime == stamp
              and (moved / "job.out.1").is_file(),
              f"{sorted(path.name for path in moved.iterdir()) if moved.is_dir() else None}")
        check("no copy of E2's tree is left aside",
              sorted(path.name for path in runs.iterdir()) == ["run-1", "run-2"],
              f"{sorted(path.name for path in runs.iterdir())}")


def test_the_benchmark_agent_arm_stops_what_the_agent_started():
    print("\n#265: a job the agent left running is stopped when its pair's turn "
          "ends")
    import os
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    driver = '''#!/usr/bin/env python3
"""A stand-in driver that starts a stand-in ORCA job in its tree and never
finishes: the run's limit is what ends it."""
import json, os, subprocess
job = os.path.join("reaction", "ts")
os.makedirs(job, exist_ok=True)
with open(os.path.join(job, "job.inp"), "w") as handle:
    handle.write("! XTB Opt\\n* xyz 0 1\\nC 0 0 0\\nH 1.09 0 0\\n*\\n")
subprocess.Popen([os.environ["ORCAMON_TEST_STANDIN"], "job.inp"], cwd=job,
                 env=dict(os.environ))
print(json.dumps({"type": "system", "subtype": "init", "session_id": "ses-1"}))
print(json.dumps({"type": "assistant", "message": {"content": [
    {"type": "text", "text": "working"}]}}))
print(json.dumps({"type": "result", "subtype": "success", "result": "working"}))
'''
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = _bench_agent_standins(base)
        (base / "path-bin" / "claude").write_text(driver)
        (base / "path-bin" / "claude").chmod(0o755)
        pidfile = base / "orca.pid"
        setfile = _bench_agent_set(base)
        env = _bench_agent_env(base, base / "calls.log", base / "state",
                               mode="silent")
        env["ORCAMON_TEST_STANDIN"] = str(standins["orca"])
        env["ORCAMON_TEST_SLEEP"] = "1"
        env["ORCAMON_TEST_PIDFILE"] = str(pidfile)
        env["TMPDIR"] = str(base / "scratch")
        (base / "scratch").mkdir(parents=True, exist_ok=True)
        done = _bench_agent_run(repo, base, standins, base / "outcomes.jsonl",
                                base / "record", "--pairs", "C.C",
                                "--set", str(setfile), "--wall-limit", "0.0014",
                                env=env, timeout=180)
        check("the run exits 0 at the wall limit", done.returncode == 0,
              (done.stdout + done.stderr)[-400:])
        pid = int(pidfile.read_text()) if pidfile.is_file() else None
        alive = False
        if pid:
            try:
                os.kill(pid, 0)
                alive = True
            except OSError:
                alive = False
        check("the job the agent started was stopped before the tree went",
              pid is not None and not alive, f"pid {pid} alive {alive}")


def test_the_benchmark_duplicates_use_passing_ts_only():
    print("\n#265: only a lower EC's passing TS is compared for a duplicate")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # A flexible guest gives the run two encounter complexes.
        run_entry = _bench_pair_entry("S3", _BENCH_METHANE, _BENCH_BUTANE,
                                      [[1, 6]], ("C", "CCCC"))
        entry = _bench_pair_entry("S3", _BENCH_METHANE, _BENCH_METHANE,
                                  [[1, 6]], ("C", "C"))
        setfile = _bench_set(root, [run_entry])
        # EC 1's own NEB-TS moves an atom of no change, so it fails the gate;
        # its one-bond fallback TS moves the Reacting pair.
        off_pair = {6: [0.02, 0.0, 0.0, 0.90, 0.0, 0.0, 0.90, 0.0, 0.0,
                        0.90, 0.0, 0.0, 0.90, 0.0, 0.0, 0.02, 0.0, 0.0,
                        0.90, 0.0, 0.0, 0.90, 0.0, 0.0, 0.90, 0.0, 0.0,
                        0.90, 0.0, 0.0]}

        def tree_with(fallback):
            tree = root / f"tree-{fallback}"
            tree.mkdir()
            _bench_ec_job(tree)
            _bench_crest(tree, "crest/B", 2)
            _bench_ec_job(tree)
            for ec in ("ec-1", "ec-2"):
                _bench_chain_ready(tree, entry, aligned=2.00, target=1.40, ec=ec)
                for step in range(1, 7):
                    _bench_opt(tree, f"{ec}/push/s{step}",
                               _bench_pair_atoms(2.00))
            _bench_ts(tree, "ec-1/ts", _bench_pair_atoms(1.50),
                      amplitudes=off_pair)
            if fallback:
                _bench_ts(tree, "ec-1/push/ts", _bench_pair_atoms(1.50),
                          amplitudes=_BENCH_TS_MODE)
            else:
                _bench_ts(tree, "ec-1/push/ts", _bench_pair_atoms(1.50),
                          amplitudes=off_pair)
            _bench_ts(tree, "ec-2/ts", _bench_pair_atoms(1.50),
                      amplitudes=_BENCH_TS_MODE)
            return tree

        done = _bench_arm(repo, "--tree", str(tree_with(True)), "--entries", "S3",
                          "--set", str(setfile))
        check("EC 2 stops as a duplicate of EC 1's passing fallback TS",
              "# ec-2: duplicate" in done.stdout
              and "ec-2/ts/irc" not in done.stdout,
              f"{(done.stdout + done.stderr)[-400:]}")
        check("EC 1's failed own TS is not what it was compared with",
              "ec-1/push/ts" in done.stdout, done.stdout[-300:])
        done = _bench_arm(repo, "--tree", str(tree_with(False)), "--entries", "S3",
                          "--set", str(setfile))
        check("without a passing fallback, an EC 2 TS equal to the failed one is "
              "not a duplicate and goes on to its IRC",
              "# ec-2: duplicate" not in done.stdout
              and "ec-2/ts/irc" in done.stdout,
              f"{(done.stdout + done.stderr)[-400:]}")


# --------------------------------------------------------------------------
# #327: a benchmark arm's reads run that arm's code
# --------------------------------------------------------------------------

def _benchmark_read_arm(root, with_helper=True):
    """An arm cut from this source with a marker in its CLI: the sandbox's
    `main` names its own file on stderr, so a read says which code ran it.
    `with_helper=False` is a base revision before the helper module."""
    import shutil
    import sys
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / "src"
    sandbox = Path(root) / "sandbox"
    shutil.copytree(source, sandbox / "src",
                    ignore=shutil.ignore_patterns("__pycache__"))
    if not with_helper:
        (sandbox / "src" / "orcamon" / "core" / "readhelper.py").unlink()
    cli = sandbox / "src" / "orcamon" / "cli" / "__init__.py"
    cli.write_text(cli.read_text()
                   + "\n_marked_main = main\n"
                   "def main(argv=None):\n"
                   "    import sys\n"
                   "    print('ORCAMON_READ_CODE:', __file__, file=sys.stderr)\n"
                   "    return _marked_main(argv)\n")
    bin_dir = Path(root) / ("bin-with-helper" if with_helper
                            else "bin-base-revision")
    bin_dir.mkdir()
    shim = bin_dir / "orcamon"
    shim.write_text(f"#!{sys.executable}\n"
                    "import sys\n"
                    f"sys.path.insert(0, {str(sandbox / 'src')!r})\n"
                    "from orcamon.cli import main\n"
                    "raise SystemExit(main(sys.argv[1:]))\n")
    shim.chmod(0o755)
    environment = {**os.environ, "HERDR_ENV": "0",
                   "PYTHONPATH": str(sandbox / "src"),
                   "ORCAMON_READ_HELPER_PID": str(Path(root) / "helper.pid")}
    return bin_dir, sandbox / "src", environment


def _benchmark_read_tree(root):
    from pathlib import Path

    tree = Path(root) / "tree"
    tree.mkdir()
    _bench_opt(tree, "opt", _bench_pair_atoms(2.00), energy=-75.25)
    return tree


def _benchmark_without_the_age(reply):
    import json

    document = json.loads(reply.stdout)
    document["job"].pop("last_output_age_s", None)
    return document


def test_a_benchmark_arms_reads_run_that_arms_code():
    print("\n#327: a benchmark arm's reads are answered by that arm's own "
          "source, not by the checkout running the benchmark")
    import json
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    if str(repo / "docs" / "skill-evals") not in sys.path:
        sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import scorer

    from test_orcamon import _ReadHelperArm

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bin_dir, src, environment = _benchmark_read_arm(root)
        tree = _benchmark_read_tree(root)
        reader = scorer.ReactionReader(_ReadHelperArm(bin_dir, environment), tree)
        done = reader.command("show", "opt", "--json")
        real = subprocess.run([str(bin_dir / "orcamon"), "show", "opt", "--json"],
                              cwd=tree, env=environment, capture_output=True,
                              text=True)
        marker = f"ORCAMON_READ_CODE: {src}/orcamon/cli/__init__.py"
        check("the read is the arm's own command's",
              done.returncode == real.returncode
              and _benchmark_without_the_age(done) == _benchmark_without_the_age(real)
              and done.stderr == real.stderr,
              f"exit {done.returncode} vs {real.returncode} "
              f"{done.stderr[-200:]!r} {real.stderr[-200:]!r}")
        check("the helper ran the arm's code",
              marker in done.stderr, done.stderr[-300:])
        check("and never the checkout running the benchmark",
              f"{repo / 'src'}/orcamon" not in done.stderr,
              done.stderr[-300:])
        check("a helper served it",
              Path(environment["ORCAMON_READ_HELPER_PID"]).is_file(),
              environment["ORCAMON_READ_HELPER_PID"])
        check("the reply is the command's JSON",
              json.loads(done.stdout)["job"]["energy_eh"] == -75.248,
              done.stdout[-200:])
        reader.close()


def test_a_benchmark_arm_without_the_helper_still_reads():
    print("\n#327: a base revision with no helper module reads through real "
          "processes and gives the same replies")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    if str(repo / "docs" / "skill-evals") not in sys.path:
        sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import scorer

    from test_orcamon import _ReadHelperArm

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        with_helper = _benchmark_read_arm(root / "new")
        base = _benchmark_read_arm(root / "base", with_helper=False)
        tree = _benchmark_read_tree(root)
        pid = Path(base[2]["ORCAMON_READ_HELPER_PID"])
        helper_arm = scorer.ReactionReader(
            _ReadHelperArm(with_helper[0], dict(with_helper[2],
                                                ORCAMON_READ_HELPER_PID=str(
                                                    Path(root) / "new.pid"))),
            tree)
        base_arm = scorer.ReactionReader(_ReadHelperArm(base[0], base[2]), tree)
        helped = helper_arm.command("show", "opt", "--json")
        fell_back = base_arm.command("show", "opt", "--json")
        marker = f"ORCAMON_READ_CODE: {base[1]}/orcamon/cli/__init__.py"
        check("the base revision answered the same reply",
              _benchmark_without_the_age(helped)
              == _benchmark_without_the_age(fell_back)
              and helped.stderr.replace(str(with_helper[1]), "") ==
              fell_back.stderr.replace(str(base[1]), ""),
              f"{fell_back.stdout[-200:]!r} {fell_back.stderr[-200:]!r}")
        check("its read ran the base revision's own code",
              marker in fell_back.stderr, fell_back.stderr[-300:])
        check("and it started no helper",
              not pid.is_file(), pid.read_text() if pid.is_file() else "")
        helper_arm.close()
        base_arm.close()

TESTS = [
    "test_a_benchmark_arms_reads_run_that_arms_code",
    "test_a_benchmark_arm_without_the_helper_still_reads",
    "test_the_scenario_runner_scores_a_recorded_stream",
    "test_the_scenario_runner_judges_before_and_after",
    "test_the_scenario_runner_sends_every_scripted_message",
    "test_the_scenario_runner_scores_a_complete_turn_whatever_the_exit_code",
    "test_the_scenario_trees_build",
    "test_the_scenario_runner_keeps_a_live_job_running",
    "test_the_scenario_runner_stand_in_prints_fukui",
    "test_the_benchmark_set_lists",
    "test_the_benchmark_set_leaves_the_scenarios_alone",
    "test_the_benchmark_listing_needs_no_rdkit",
    "test_the_benchmark_converter_converts_a_reactions_file",
    "test_the_benchmark_solution_set_is_valid",
    "test_the_benchmark_solution_arm_plans_alpb",
    "test_the_benchmark_scores_the_solution_barrierless_rule",
    "test_the_benchmark_set_carries_every_mapped_reaction",
    "test_the_benchmark_scores_a_plain_hit",
    "test_the_benchmark_scores_through_symmetry",
    "test_the_benchmark_scores_a_degenerate_exchange",
    "test_the_benchmark_scores_the_product_graph_diagnostic",
    "test_the_benchmark_gates_a_ts_both_ways",
    "test_the_benchmark_scores_a_barrierless_neb_path",
    "test_the_benchmark_scorer_stage_order",
    "test_the_benchmark_scorer_uses_the_packages_ec_stage",
    "test_the_benchmark_gate_reads_the_sets_changes",
    "test_the_benchmark_fails_on_endpoints",
    "test_the_benchmark_reads_no_barrier",
    "test_the_benchmark_scores_a_fallback_ts",
    "test_the_benchmark_push_start_follows_the_drift_rule",
    "test_the_benchmark_no_barrier_leaves_the_other_stages_alone",
    "test_the_benchmark_a_revert_is_no_stable_product_for_every_set_size",
    "test_the_benchmark_a_revert_scores_the_push_fallback",
    "test_the_benchmark_scorer_reads_no_scan_path",
    "test_the_benchmark_reports_built_failed",
    "test_the_benchmark_reports_a_limit",
    "test_the_benchmark_scores_out_of_scope",
    "test_the_benchmark_resumes_from_its_store",
    "test_the_benchmark_scores_every_entry_from_bonds",
    "test_the_benchmark_takes_bonds_from_connectivity",
    "test_the_benchmark_writes_the_record",
    "test_the_benchmark_record_counts_the_reference_products",
    "test_the_benchmark_record_counts_the_levels_answer",
    "test_the_benchmark_record_accounts_for_the_set",
    "test_the_benchmark_record_names_its_header_and_terms",
    "test_the_benchmark_record_counts_the_new_stages",
    "test_the_benchmark_record_funnel_counts_a_stable_target",
    "test_the_benchmark_record_keeps_and_renders_earlier_records",
    "test_the_benchmark_record_shows_0ab3690_before_aad5591",
    "test_the_benchmark_record_holds_no_orca_data",
    "test_the_benchmark_record_shows_the_gap_between_the_arms",
    "test_the_benchmark_scores_a_sibling_reaction",
    "test_the_benchmark_arm_lists_its_runs",
    "test_the_benchmark_arm_builds_r69_as_the_singlet",
    "test_the_benchmark_arm_maps_the_pair_through_symmetry",
    "test_the_benchmark_arm_reads_bonds_like_connectivity",
    "test_the_benchmark_arm_plans_the_dock_line",
    "test_the_benchmark_arm_takes_guest_points",
    "test_the_benchmark_arm_skips_a_guest_with_no_docked_pose",
    "test_the_benchmark_arm_redoes_a_push_step_that_leaves_the_set",
    "test_the_benchmark_arm_keeps_the_meant_spin_state",
    "test_the_benchmark_arm_steps_into_the_aligned_ec",
    "test_the_benchmark_arm_stops_at_a_matching_aligned_ec",
    "test_the_benchmark_arm_dry_prints_the_set_chain_in_order",
    "test_the_benchmark_arm_plan_matches_the_full_plan",
    "test_the_benchmark_arm_guesses_the_fallback_step",
    "test_the_benchmark_arm_fallback_takes_the_unconstrained_input",
    "test_the_benchmark_given_product_dry_line",
    "test_the_benchmark_given_product_records_a_refusal",
    "test_the_benchmark_record_separates_the_given_product",
    "test_the_benchmark_arm_starts_from_the_constrained_aligned_ec_on_drift",
    "test_the_benchmark_arm_plans_the_neb_ts_and_gates_its_ts",
    "test_the_benchmark_arm_gives_the_optimised_ec_its_cycle_limit",
    "test_the_benchmark_arm_merges_duplicates",
    "test_the_benchmark_arm_reads_the_irc_ends",
    "test_the_benchmark_arm_retries_an_endpoint_once",
    "test_the_benchmark_arm_divides_the_cores",
    "test_the_benchmark_arm_gives_crest_the_cores",
    "test_the_benchmark_arm_lines_run_past_argument_checking",
    "test_the_benchmark_arm_dry_starts_no_binary",
    "test_the_benchmark_arm_is_documented_and_freezes_orcamon",
    "test_the_benchmark_exploration_line_scores_a_pair",
    "test_the_benchmark_procedure_arm_runs_the_given_set_through_explore",
    "test_the_benchmark_procedure_arm_runs_the_given_product_through_explore",
    "test_the_benchmark_procedure_arm_needs_its_binaries",
    "test_the_benchmark_procedure_arm_uses_only_the_given_binaries",
    "test_the_benchmark_procedure_arm_stops_at_the_wall_limit",
    "test_the_benchmark_procedure_arm_reports_a_failed_job",
    "test_the_benchmark_arm_asks_show_before_a_search_fails",
    "test_the_benchmark_arm_records_a_refused_resolve",
    "test_the_benchmark_procedure_arm_hits_end_to_end",
    "test_the_benchmark_procedure_arm_docks_again_without_the_topology_check",
    "test_the_benchmark_procedure_arm_redoes_a_strayed_push_step_end_to_end",
    "test_the_benchmark_procedure_arm_restores_a_refused_held_step",
    "test_the_benchmark_procedure_arm_takes_the_push_fallback",
    "test_the_benchmark_procedure_arm_reports_a_revert_for_every_set_size",
    "test_the_benchmark_procedure_arm_takes_the_fallback_after_a_revert",
    "test_the_benchmark_procedure_arm_runs_neb_ts_after_a_revert_to_another_minimum",
    "test_the_benchmark_procedure_arm_takes_the_fallback_after_another_reaction",
    "test_the_benchmark_procedure_arm_takes_the_push_peak_as_its_ts_guess_on_request",
    "test_the_benchmark_procedure_arm_labels_a_development_line_on_request",
    "test_the_benchmark_procedure_arm_retries_an_endpoint_without_frequencies",
    "test_the_benchmark_procedure_arm_writes_a_constraint_free_neb_ts",
    "test_the_benchmark_procedure_arm_resumes",
    "test_the_benchmark_procedure_arm_is_interrupted",
    "test_the_benchmark_procedure_arm_is_isolated",
    "test_the_runner_works_under_the_suites_own_tmpdir",
    "test_the_benchmark_procedure_arm_is_documented_and_freezes_orcamon",
    "test_the_benchmark_agent_arm_prompts_the_pair",
    "test_the_benchmark_agent_arm_has_a_scripted_person",
    "test_the_benchmark_agent_arm_scores_each_pair",
    "test_the_benchmark_agent_arm_records_the_planned_set",
    "test_the_benchmark_record_shows_the_planned_sets",
    "test_the_benchmark_record_shows_the_agents_questions_and_gap",
    "test_the_benchmark_agent_arm_refuses_and_resumes",
    "test_the_benchmark_agent_arm_isolates_the_driver",
    "test_the_benchmark_agent_arm_is_documented_and_freezes_orcamon",
    "test_the_benchmark_arm_docks_a_flexible_partner_from_its_crest_job",
    "test_the_benchmark_runs_do_not_poison_each_other",
    "test_the_benchmark_score_tree_and_dry_leave_other_state",
    "test_the_benchmark_record_counts_limits_and_failed_jobs",
    "test_the_benchmark_resumes_by_pair_and_cgr_class",
    "test_the_benchmark_cgr_tells_a_ring_from_two_rings",
    "test_the_benchmark_resumes_a_chain_cut_mid_run",
    "test_the_benchmark_cleans_and_resumes_an_interrupted_run",
    "test_the_benchmark_agent_arm_stops_what_the_agent_started",
    "test_the_benchmark_duplicates_use_passing_ts_only",
    "test_the_benchmark_arm_reads_the_ecs_own_elements",
    "test_propose_product_writes_one_set_and_the_benchmark_line_runs",
    "test_the_benchmark_duplicate_measures_each_ecs_own_pairs",
    "test_the_benchmark_scores_a_reacted_ec_as_barrierless",
    "test_the_benchmark_solution_record_has_its_own_folder",
]


if __name__ == "__main__":
    from test_monitor import run_script

    with _suite_tmpdir():
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES)
    raise SystemExit(code)
