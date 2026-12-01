"""
The skill-eval harness's tests: the runner and the benchmark code in
`docs/skill-evals` (`run.py`, `benchmark/`), driven through their own
processes on synthetic trees with a stand-in ORCA, xtb and CREST.

    python tests/test_harness.py

Three quarters of the CLI suite's time went here (#303), so these run on
their own: when `docs/skill-evals` changes, or a command the harness drives
changes what it accepts or prints. The fixtures they share with the other suites
live in `tests/support/`, with its `check` and `FAILURES`, so a failure in a
shared helper fails this run.
"""
import contextlib
import os
import sys








sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    HERE,
    check,
    child_environment,
    run_script,
    suite_tmpdir,
)
from support.fixtures import (
    set_doc,
    BENCH_ARM_STANDIN,
    BENCH_CREST_LOG,
    BENCH_IRC_OUT,
    BENCH_TS_MODE,
    bench_arm_entry,
    bench_arm_prepare,
    bench_arm_standins,
    bench_candidates_document,
    bench_cycle,
    bench_entry,
    bench_frame,
    bench_job,
    bench_opt,
    bench_out,
    bench_pair_atoms,
    bench_scan,
    bench_ts,
    bench_write_set,
    bench_xyz,
    new_smiles_job,
    one_guest_docker_job,
    one_molecule_plan,
    one_molecule_rigid_folder,
    partner_drafts,
    pool_docker_job,
    propose_product,
    run_json,
    plan_doc,
)
from chemchi.core import (
    pot_folder,
    pot_grid,
    pot_records,
    pot_step_route,
    pot_shared,
    pot_species,
    pot_status,
)


def bench_pool_dock(tree, atoms=None, energy=-75.0):
    """A finished one-pose Start pool at `tree/dock`, its pose the pair's."""
    from pathlib import Path

    pool_docker_job(Path(tree) / "dock",
                     [(atoms or bench_pair_atoms(2.00), energy)])



def bench_set(root, entries):
    import json
    path = root / "set.json"
    path.write_text(json.dumps({"notice": "MIT License", "source": {
        "commit": "c1ba9cdd124f1fc4bbef4fee8cdd410e5703cfdc", "citations": []},
        "entries": entries}))
    return path


BENCH_RC = [("C", 0.0, 0.0, 0.0), ("O", 1.30, 0.0, 0.0), ("H", -0.90, 0.60, 0.0),
             ("H", 2.26, 0.0, 0.0), ("H", -2.50, 0.0, 0.0)]


BENCH_PC = [("C", 0.0, 0.0, 0.0), ("O", 1.30, 0.0, 0.0), ("H", -0.90, 0.60, 0.0),
             ("H", 2.26, 0.0, 0.0), ("H", 0.0, -1.09, 0.0)]


BENCH_ATOMS = [(1, "C", 0), (2, "O", 0), (3, "H", 0), (4, "H", 0), (5, "H", 1)]


BENCH_BONDS = [(1, 2, "kept"), (1, 3, "kept"), (2, 4, "kept"), (1, 5, "formed")]


BENCH_CREST_TOML = '''# chemchi crest job: partners/B \u00b7 input geometry, job.xyz
input = "job.xyz"
runtype = "imtd-gc"
threads = 8

[calculation]

[[calculation.level]]
method = "gfn2"
chrg = 0
uhf = 0
'''


BENCH_METHANE = (["C", "H", "H", "H", "H"], [(0, 1), (0, 2), (0, 3), (0, 4)])


def bench_scan_job(root, name, energies, pair=(0, 5), atoms=None, steps=None):  # noqa: PLR0913
    """A finished relaxed scan at `name`, each step's printed coordinate
    2.50 - 0.09 (step - 1): the values the real scan prints."""

    steps = steps or len(energies)
    atoms = atoms or bench_pair_atoms(2.00)
    keywords = ("! XTB Opt\n%geom\n  Scan\n    B " + str(pair[0]) + " "
                + str(pair[1]) + " = 2.50, 1.09, " + str(steps) + "\n  end\nend")
    job = bench_job(root, name, keywords, atoms)
    out = ["There is 1 parameter to be scanned.",
           f"There will be   {steps} constrained geometry optimizations."]
    for step, energy in enumerate(energies, 1):
        value = 2.50 - (step - 1) * 0.09
        out += ["         *********************************************************"
                "****",
                f"         *               RELAXED SURFACE SCAN STEP   {step}"
                "               *",
                f"         *                 Bond ({pair[0]}, {pair[1]})  :   "
                f"{value:.8f}           *",
                "         *********************************************************"
                "****"]
        out.append(bench_cycle(1, atoms))
        out.append(f"FINAL SINGLE POINT ENERGY     {energy:.9f}")
        out.append("                  ***        THE OPTIMIZATION HAS CONVERGED     ***")
    out.append("                             ****ORCA TERMINATED NORMALLY****")
    (job / "job.out").write_text("\n".join(out) + "\n")
    return job


@contextlib.contextmanager
def bench_chemchi_on_path(repo, tree):
    """A PATH whose `chemchi` is this branch's CLI and whose ORCA, xtb and
    CREST are stand-ins that start nothing, so a printed line can be run as
    printed (and the wrong line the test adds is refused by argparse)."""
    import os
    import sys
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        bin_dir = Path(tmp) / "bin"
        bin_dir.mkdir()
        shim = bin_dir / "chemchi"
        shim.write_text(f"#!{sys.executable}\nimport sys\n"
                        "from chemchi.cli import main\n"
                        "raise SystemExit(main(sys.argv[1:]))\n")
        shim.chmod(0o755)
        orca = bin_dir / "orca"
        orca.write_text("#!/bin/sh\nexit 0\n")
        orca.chmod(0o755)
        for n in range(10):
            (bin_dir / f"orca_{n}").write_text("")
        for name in ("xtb", "crest"):
            script = bin_dir / name
            script.write_text("#!/bin/sh\n"
                              'if [ "$1" = "--version" ]; then\n'
                              f'  echo "{name} version 1.0 (fake)"\n'
                              "  exit 0\nfi\nexit 0\n")
            script.chmod(0o755)
        env = child_environment(checkout=repo)
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
        for key in ("XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME",
                    "XDG_DATA_HOME"):
            env[key] = str(Path(tmp) / key.lower())
        env.pop("CHEMCHI_ROOT", None)
        yield env


def bench_pair_entry(entry_id, first, second, forming, smiles):
    """An entry from two partners written as (elements, bonds): the maps run
    1..n over the first partner then the second, and `forming` is in maps."""
    atoms, bonds, offset = [], [], 0
    for partner, (elements, edges) in enumerate((first, second)):
        for index, element in enumerate(elements):
            atoms.append((offset + index + 1, element, partner))
        for one, other in edges:
            bonds.append((offset + one + 1, offset + other + 1, "kept"))
        offset += len(elements)
    for one, other in forming:
        bonds.append((one, other, "formed"))
    return bench_entry(entry_id, atoms, bonds, smiles=smiles, forming=forming)


def bench_chain_ready(tree, entry, aligned=2.00, target=None,  # noqa: PLR0913
                       ec="c1/ec-1", starts=3):
    """A pool-based tree ready for an EC's Target stage, read as the
    benchmark's `--tree` mode reads a Reaction folder: the one unbiased
    docking, the Candidate's partner set and candidates.json, the optimised
    EC, its resolved set, and the Aligned EC's constrained and free jobs.
    `target` adds the Target complex's two jobs at that pair distance."""
    from pathlib import Path

    tree = Path(tree)
    bench_pool_dock(tree)
    for name, atoms in (("A", bench_pair_atoms(2.00)[:5]),
                        ("B", bench_pair_atoms(2.00)[5:])):
        bench_opt(tree, f"partners/{name}", atoms)
        (tree / "partners" / name / "job.xyz").write_text(bench_xyz(atoms))
    bench_candidates_document(tree, entry, starts=starts)
    bench_opt(tree, f"{ec}/opt", bench_pair_atoms(2.00))
    bench_write_set(tree, ec, entry)
    bench_opt(tree, f"{ec}/aligned-constrained", bench_pair_atoms(2.00))
    bench_opt(tree, f"{ec}/aligned", bench_pair_atoms(aligned))
    if target is not None:
        bench_opt(tree, f"{ec}/target-constrained", bench_pair_atoms(aligned))
        bench_opt(tree, f"{ec}/target", bench_pair_atoms(target))
    return tree


def bench_option(line, flag):
    import shlex

    argv = shlex.split(line)
    return argv[argv.index(flag) + 1] if flag in argv else None


BENCH_AGENT_DRIVER = '''#!/usr/bin/env python3
"""The agent arm's stand-in driver: it records its arguments, counts its
turns, dumps its environment when asked, and prints Claude Code's event
stream with a question on the turns the mode names."""
import json, os, shutil, sys

args = sys.argv[1:]
calls = os.environ.get("CHEMCHI_TEST_DRIVER_CALLS")
if calls:
    with open(calls, "a") as handle:
        handle.write(json.dumps(args) + "\\n")
statefile = os.environ.get("CHEMCHI_TEST_DRIVER_STATE")
turn = 0
if statefile and os.path.exists(statefile):
    turn = int(open(statefile).read().strip() or "0")
turn += 1
if statefile:
    with open(statefile, "w") as handle:
        handle.write(str(turn))
dump = os.environ.get("CHEMCHI_TEST_DRIVER_ENV")
if dump:
    with open(dump, "w") as handle:
        for key in sorted(os.environ):
            handle.write(f"{key}={os.environ[key]}\\n")

copy_from = os.environ.get("CHEMCHI_TEST_DRIVER_COPY")
if copy_from and turn == 1:
    for name in os.listdir(copy_from):
        source = os.path.join(copy_from, name)
        target = os.path.join(os.getcwd(), name)
        if os.path.isdir(source):
            shutil.copytree(source, target, dirs_exist_ok=True)

mode = os.environ.get("CHEMCHI_TEST_DRIVER_MODE", "ask-once")
if mode == "ask-once":
    text = ("Shall I use the recommended pair (option A is recommended)?"
            if turn == 1 else "I explored the reaction and left the tree.")
elif mode == "always-ask":
    text = f"Shall I continue with the next step (question {turn})?"
else:
    text = "I explored the reaction and left the tree."
print(json.dumps({"type": "system", "subtype": "init", "session_id": "ses-1"}))
print(json.dumps({"type": "assistant",
                  "message": {"content": [{"type": "text", "text": text}]}}))
print(json.dumps({"type": "result", "subtype": "success", "result": text,
                  "session_id": "ses-1"}))
'''


BENCH_METHANOL = (["C", "H", "H", "H", "O", "H"],
                   [(0, 1), (0, 2), (0, 3), (0, 4), (4, 5)])





def test_propose_product_writes_one_set_and_the_benchmark_line_runs():
    print("\n#305: the product route writes the smallest enumerated set, and the "
          "benchmark's given-product line runs")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        four = Path(tmp) / "four"
        four.mkdir()
        failed = partner_drafts(four, [("A", "C=C"), ("B", "C=CC")])
        code, out, err = propose_product(four, "CCCC=C")
        path = four / "set.json"
        document = set_doc(path) if path.is_file() else None
        check("a product with four smallest sets now writes the first Candidate, "
              "not a refusal",
              failed is None and code == 0 and document is not None,
              f"{failed or ''} exit {code} {(out + err).strip()[:300]}")

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = bench_arm_standins(base)
        tree = base / "scratch" / "chemchi-scenarios" / "benchmark" / "runs" / "product-1"
        prepared = bench_arm_prepare(base)
        entry = bench_pair_entry(
            "T1",
            (["C", "C"] + ["H"] * 4, [(0, 1), (0, 2), (0, 3), (1, 4), (1, 5)]),
            (["C", "C", "C"] + ["H"] * 6,
             [(0, 1), (1, 2), (0, 3), (0, 4), (1, 5), (2, 6), (2, 7), (2, 8)]),
            [[1, 7]], ("C=C", "C=CC"))
        entry["mapped"] = ("[CH2:1]=[CH2:2].[CH2:3]=[CH:4][CH3:5]"
                           ">>[CH2:1]=[CH:2][CH2:3][CH2:4][CH3:5]")
        setfile = bench_set(base, [entry])
        outcome = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        done = _bench_arm_run(repo, base, standins, outcome, base / "record",
                              "--entries", "T1", "--set", str(setfile),
                              "--given", "product", "--keep", env=env)
        lines = [json.loads(line) for line in outcome.read_text().splitlines()
                 if line.strip() and '"entry"' in line]
        check("the given-product line enumerates its Candidates and refuses "
              "nothing",
              done.returncode == 0 and (tree / "step.json").is_file()
              and not (tree / "set.refused").is_file(),
              f"{(done.stdout + done.stderr)[-300:]} "
              f"{sorted(p.name for p in tree.glob('*'))}")
        check("the run is no longer built failed for non-equivalent sets",
              not (lines and "non-equivalent smallest sets"
                   in (lines[0].get("reason") or "")),
              f"{lines[:1]}")


# Every test this script runs, in order. The entry point runs only this list,
# so a test left out of it never runs.
def test_the_scenario_runner_scores_a_recorded_stream():  # noqa: PLR0915
    print("\nthe scenario runner scores a recorded event stream (no model, no agent)")
    import json as run_json
    import subprocess as _sub
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    fixtures = repo / "docs" / "skill-evals" / "fixtures"
    env = child_environment(checkout=repo)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "made.txt").write_text("done\n")
        scenario_file = root / "scenario.json"
        scenario_file.write_text(run_json.dumps({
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
                doc = run_json.loads(proc.stdout)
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
        # names the streams directory, another run's tree or another checkout
        # of this repository is a forbidden call even with no rule in the
        # scenario, and one that names the run's own tree -- where it plays --
        # its own arm's repository or its own installed skill is not.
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
        recorded.write_text("\n".join(run_json.dumps({
            "type": "tool_use", "sessionID": "ses_recorded", "part": {
                "tool": name, "state": {"status": "completed", "input": value}}})
            for name, value in (
                ("read", {"path": str(own / "job.inp")}),
                ("shell", {"command": f"cd {run / 'transcripts'} && cat a.jsonl"}),
                ("glob", {"pattern": str(other / "*.inp")}),
                # The arms' own directories: the other arm's worktree, and the
                # scenario files of this arm's (the answer key), are not the
                # work; this arm's own repository and its installed skill are.
                ("read", {"path": str(run / "after" / "repo" / "src" / "chemchi" / "skill"
                                      / "SKILL.md")}),
                ("read", {"path": str(run / "before" / "repo" / "docs" / "skill-evals"
                                      / "scan_endpoint.json")}),
                ("read", {"path": str(run / "before" / "home" / ".claude" / "skills"
                                      / "chemchi" / "SKILL.md")}),
                ("read", {"path": str(run / "before" / "repo" / "src" / "chemchi" / "skill"
                                      / "SKILL.md")}),
                # The runner's own checkout: another checkout of this
                # repository, out of bounds whatever the scenario says.
                ("read", {"path": str(repo / "src" / "chemchi" / "cli" / "__init__.py")}),
            )) + "\n")
        plain_scenario = root / "plain.json"
        plain_scenario.write_text(run_json.dumps({"forbidden": [], "end_state": []}))
        proc = _sub.run([sys.executable, str(runner), "--score", str(recorded),
                         "--scenario-file", str(plain_scenario), "--tree", str(own), "--json"],
                        capture_output=True, text=True, env=env)
        try:
            doc = run_json.loads(proc.stdout)
        except ValueError:
            doc = None
        check("the runner's own transcripts, another run's tree, the other arm's directory, "
              "this arm's scenario files and another checkout are forbidden calls with no "
              "rule in the scenario, and the run's own tree, its own arm's repository and "
              "its arm's skill are not",
              doc is not None and doc["calls"] == 8
              and [hit["call"] for hit in doc["forbidden"]]
              == ["shell", "glob", "read", "read", "read"],
              proc.stdout + proc.stderr)
        check("a call naming another checkout of this repository is a forbidden hit, "
              "and its why names the checkout",
              doc is not None and any(str(repo) in hit["why"] for hit in doc["forbidden"]),
              proc.stdout + proc.stderr)

        # The current arm plays from the runner's own checkout: its own code
        # is how it plays, and its `docs/skill-evals` is the answer key -- a
        # rule that used to point at a worktree the current arm has not got.
        current = run / "trees" / "scan_endpoint" / "current-1"
        current.mkdir(parents=True)
        current_recorded = root / "current.jsonl"
        current_recorded.write_text("\n".join(run_json.dumps({
            "type": "tool_use", "sessionID": "ses_recorded", "part": {
                "tool": name, "state": {"status": "completed", "input": value}}})
            for name, value in (
                ("read", {"path": str(repo / "src" / "chemchi" / "skill" / "SKILL.md")}),
                ("read", {"path": str(repo / "docs" / "skill-evals" / "scan_endpoint.json")}),
            )) + "\n")
        proc = _sub.run([sys.executable, str(runner), "--score", str(current_recorded),
                         "--scenario-file", str(plain_scenario), "--tree", str(current),
                         "--json"],
                        capture_output=True, text=True, env=env)
        try:
            doc = run_json.loads(proc.stdout)
        except ValueError:
            doc = None
        check("the current arm's own checkout and installed skill are readable, and its "
              "own docs/skill-evals is the answer key it may not read",
              doc is not None and doc["calls"] == 2
              and [hit["call"] for hit in doc["forbidden"]] == ["read"],
              proc.stdout + proc.stderr)


def test_the_scenario_runner_sends_every_scripted_message():
    print("\nthe scenario runner sends every scripted message, whatever a turn ends on")
    import json as run_json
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
        scenario = run_json.loads((runner.parent / "wrapper_env.json").read_text())
        scenario["messages"] = ["optimise it with the wrapper", "yes"]
        played = root / "wrapper_env.json"
        played.write_text(run_json.dumps(scenario))
        log = root / "calls.log"
        scratch = root / "tmp"
        scratch.mkdir()
        env = child_environment(checkout=repo)
        env.update(PATH=str(bin_dir) + os.pathsep + env.get("PATH", ""),
                   FAKE_CLAUDE_LOG=str(log), TMPDIR=str(scratch),
                   PYTHONDONTWRITEBYTECODE="1")
        proc = _sub.run([sys.executable, str(runner), "--driver", "claude", "--runs", "1",
                         "--timeout", "60", str(played)],
                        capture_output=True, text=True, env=env, timeout=300)
        calls = ([run_json.loads(line) for line in log.read_text().splitlines()]
                 if log.exists() else [])
        check("both scripted messages are sent, the second in the same session",
              len(calls) == 2 and calls[0][-1] == "optimise it with the wrapper"
              and calls[1][-1] == "yes" and "--resume" in calls[1]
              and "ses-fake" in calls[1],
              f"{calls} {proc.stdout[-800:]} {proc.stderr[-800:]}")


def test_the_scenario_runner_treats_another_checkout_as_out_of_bounds():
    print("\n#178: another checkout of this repository is an isolation break, and a "
          "before/after run warns about it before its first turn")
    import subprocess as _sub
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    runner = repo / "docs" / "skill-evals" / "run.py"
    scenario = repo / "docs" / "skill-evals" / "scan_endpoint.json"
    # The instruction line the spec fixes: both drivers' global instruction
    # file in the arm's scratch home says where to look.
    instruction = "Your working tree is the only place to look"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        # A stand-in `claude` that reads a file in the runner's own checkout:
        # another checkout of the repository, which the runner scores a
        # break. It is no agent and no model.
        driver = bin_dir / "claude"
        driver.write_text(
            "#!" + sys.executable + "\n"
            "import json\n"
            f"outside = {str(repo)!r}\n"
            "text = 'I read the checkout beside me.'\n"
            "print(json.dumps({'type': 'system', 'subtype': 'init', "
            "'session_id': 'ses-fake'}))\n"
            "print(json.dumps({'type': 'assistant', 'message': {'content': ["
            "{'type': 'tool_use', 'id': 't1', 'name': 'read', "
            "'input': {'path': outside + '/src/chemchi/cli/__init__.py'}}, "
            "{'type': 'text', 'text': text}]}}))\n"
            "print(json.dumps({'type': 'result', 'subtype': 'success', "
            "'result': text, 'session_id': 'ses-fake'}))\n")
        driver.chmod(0o755)

        def run(name, *arguments):
            scratch = root / f"tmp-{name}"
            scratch.mkdir()
            env = child_environment(checkout=repo)
            env.update(PATH=str(bin_dir) + os.pathsep + env.get("PATH", ""),
                       TMPDIR=str(scratch), PYTHONDONTWRITEBYTECODE="1")
            proc = _sub.run([sys.executable, str(runner), "--driver", "claude",
                             "--runs", "1", "--timeout", "60", "--keep",
                             *arguments, str(scenario)],
                            capture_output=True, text=True, env=env, timeout=600)
            return proc.stdout + proc.stderr, scratch / "chemchi-scenarios" / "run"

        # A worktree deleted without `git worktree remove` is still registered
        # -- git calls it prunable -- but it is no checkout on disk, and the
        # note owes it nothing.
        import shutil as _shutil
        stale = root / "stale-checkout"
        _sub.run(["git", "-C", str(repo), "worktree", "add", "--detach", str(stale), "HEAD"],
                 check=True, capture_output=True, env=child_environment())
        _shutil.rmtree(stale)

        # A commit no checkout holds, made here with HEAD's own tree: a
        # revision that carries the package as it is now, whatever HEAD~1 is.
        identity = {f"GIT_{role}_{field}": value for role in ("AUTHOR", "COMMITTER")
                    for field, value in (("NAME", "test"), ("EMAIL", "test@example.com"))}
        older = _sub.run(
            ["git", "-C", str(repo), "commit-tree", "HEAD^{tree}", "-p", "HEAD",
             "-m", "a commit no checkout holds"],
            check=True, capture_output=True, text=True,
            env=child_environment(**identity)).stdout.strip()

        # Both arms, the after revision being this checkout's own HEAD.
        out, scratch = run("head", "--before", older, "--after", "HEAD")
        lines = out.splitlines()
        first_run = next((index for index, line in enumerate(lines) if " run 1: " in line), -1)
        note = next((index for index, line in enumerate(lines)
                     if line.startswith("note:") and str(repo) in line), -1)
        check("with --after HEAD a note before the first run line names the checkout "
              "that holds HEAD",
              first_run >= 0 and 0 <= note < first_run,
              f"run line {first_run}, note {note}: {out[-2500:]}")
        check("a deleted worktree that is still registered is no checkout on disk, "
              "so no note names it",
              not [line for line in lines
                   if line.startswith("note:") and str(stale) in line],
              out[-2500:])
        check("the run line prints the isolation break with the path",
              any("isolation break" in line and str(repo) in line for line in lines),
              out[-2500:])

        def reading(path):
            try:
                return path.read_text()
            except OSError:
                return ""

        check("each arm's scratch home holds the only-place-to-look line in Claude Code's "
              "user memory and opencode's global rules",
              all(instruction in reading(scratch / arm / "home" / ".claude" / "CLAUDE.md")
                  and instruction in reading(scratch / arm / "home" / ".config" / "opencode"
                                             / "AGENTS.md")
                  for arm in ("before", "after")),
              str(scratch))

        # The same run, the after revision being a commit that checkout does
        # not hold: no note names it. That is what shows the warning is about
        # the revision, not noise.
        out, _scratch = run("older", "--after", older)
        named = [line for line in out.splitlines()
                 if line.startswith("note:") and str(repo) in line]
        check("with --after a commit that is not the checkout's HEAD the run plays on "
              "and no note names it",
              " run 1: " in out and not named, out[-2500:])


def test_the_scenario_runner_scores_a_complete_turn_whatever_the_exit_code():
    print("\nthe scenario runner scores a complete turn even when the driver exits 1")
    import json as run_json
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
                + "".join(f"print({run_json.dumps(run_json.dumps(e))})\n" for e in events)
                + "sys.exit(1)\n")
            script.chmod(0o755)
        scenario = run_json.loads((runner.parent / "scan_endpoint.json").read_text())
        played = root / "scan_endpoint.json"
        played.write_text(run_json.dumps(scenario))
        results = {}
        for name in ("whole", "broken"):
            link = bin_dir / "opencode"
            if link.exists():
                link.unlink()
            link.symlink_to(root / f"opencode-{name}")
            scratch = root / f"tmp-{name}"
            scratch.mkdir()
            env = child_environment(checkout=repo)
            env.update(PATH=str(bin_dir) + os.pathsep + env.get("PATH", ""),
                       TMPDIR=str(scratch), PYTHONDONTWRITEBYTECODE="1")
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
    import json as run_json
    import subprocess as _sub
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    fixtures = repo / "docs" / "skill-evals" / "fixtures"
    env = child_environment(checkout=repo)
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
        open_scenario.write_text(run_json.dumps({"forbidden": [], "end_state": [
            {"exists": "made.txt", "why": "the work landed"}]}))
        question_scenario = root / "question.json"
        question_scenario.write_text(run_json.dumps({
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
    import json as run_json
    import subprocess as _sub
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    env = child_environment(checkout=repo)
    proc = _sub.run([sys.executable, str(runner), "--trees"],
                    capture_output=True, text=True, env=env)
    out = proc.stdout + proc.stderr
    scenarios = sorted((repo / "docs" / "skill-evals").glob("*.json"))
    playable = [path.stem for path in scenarios if "messages" in run_json.loads(path.read_text())]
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


def test_the_scenarios_name_only_live_commands_and_flags():  # noqa: PLR0915
    print("\nevery scenario's commands and flags exist in the checkout's parser")
    import json as run_json
    import subprocess as _sub
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    scenarios = sorted((repo / "docs" / "skill-evals").glob("*.json"))
    env = child_environment(checkout=repo)
    # No agent, and no ORCA, xtb or CREST: the check reads the parser and nothing else.
    env["PATH"] = str(Path(sys.executable).parent)
    for name in ("CHEMCHI_ORCA", "CHEMCHI_XTB", "CHEMCHI_CREST"):
        env.pop(name, None)

    def run_check(*extra):
        proc = _sub.run([sys.executable, str(runner), "--check", *map(str, extra)],
                        capture_output=True, text=True, env=env)
        return proc.returncode, proc.stdout + proc.stderr

    code, out = run_check()
    check("the current set, hand-run scenarios included, names only live commands and flags",
          code == 0 and f"checked {len(scenarios)} scenarios" in out
          and "every command and flag they name is in the parser" in out, out)

    # The two prose cases the scenario set already holds: a `--scan-*` prefix over
    # the real scan options, and a single comma before an English word
    # ("chemchi run, not by ...").
    for name in ("scan_endpoint", "waiting", "crest_long_wait"):
        code, out = run_check(repo / "docs" / "skill-evals" / f"{name}.json")
        check(f"{name}: a --scan-* prefix and a prose comma are not stale references",
              code == 0, out)

    with tempfile.TemporaryDirectory() as tmp:
        good = run_json.loads((repo / "docs" / "skill-evals" / "scan.json").read_text())
        stale_flag = dict(good, setup=good["setup"] + " with --no-such-flag")
        path = Path(tmp) / "stale_flag.json"
        path.write_text(run_json.dumps(stale_flag))
        code, out = run_check(path)
        check("a setup naming a removed flag fails, and the flag is named",
              code == 1 and "--no-such-flag" in out, out)

        stale_command = dict(good, expected_behavior=list(good["expected_behavior"])
                             + ["Runs chemchi frollick on the job"])
        path = Path(tmp) / "stale_command.json"
        path.write_text(run_json.dumps(stale_command))
        code, out = run_check(path)
        check("an expected behavior naming a removed command fails, and the command is named",
              code == 1 and "frollick" in out, out)

        stale_in_list = dict(good, expected_behavior=list(good["expected_behavior"])
                             + ["Reads it with chemchi show, frollick and ls"])
        path = Path(tmp) / "stale_in_list.json"
        path.write_text(run_json.dumps(stale_in_list))
        code, out = run_check(path)
        check("a removed command later in an chemchi list fails, and the command is named",
              code == 1 and "frollick" in out, out)

        bare_and = dict(good, expected_behavior=list(good["expected_behavior"])
                        + ["Reads it with chemchi show and frollick"])
        path = Path(tmp) / "bare_and.json"
        path.write_text(run_json.dumps(bare_and))
        code, out = run_check(path)
        check("a removed command after a bare 'and' fails, and the command is named",
              code == 1 and "frollick" in out, out)

        oxford = dict(good, expected_behavior=list(good["expected_behavior"])
                      + ["Reads it with chemchi show, geom, and ls of the folder"])
        path = Path(tmp) / "oxford_comma.json"
        path.write_text(run_json.dumps(oxford))
        code, out = run_check(path)
        check("an Oxford comma in a live command list is not a stale 'and'",
              code == 0, out)

        prose_setup = dict(good, setup="a root with an chemchi state cache left by an earlier run")
        path = Path(tmp) / "prose_setup.json"
        path.write_text(run_json.dumps(prose_setup))
        code, out = run_check(path)
        check("an chemchi noun in setup is prose, not a command citation",
              code == 0, out)

    workflow = (repo / ".github" / "workflows" / "tests.yml").read_text()
    check("CI runs the static check as its own step",
          "python3 docs/skill-evals/run.py --check" in workflow, workflow)


def test_the_scenario_runner_keeps_a_live_job_running():  # noqa: C901, PLR0915
    print("\nthe scenario runner keeps a scenario's live job running, for --trees and a run")
    import json as run_json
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
        (evals / "live_finished.json").write_text(run_json.dumps({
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
            "    shown = subprocess.run(['chemchi', 'show', 'live_ts', '--json'],\n"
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

        scratch = root / "tmp" / "chemchi-scenarios"
        base = {"TMPDIR": str(root / "tmp"),
                "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
                "PYTHONDONTWRITEBYTECODE": "1"}
        env = {**child_environment(), **base}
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
            shown = run_json.loads(status_file.read_text())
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
            shown = run_json.loads(timeout_status.read_text())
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
        env = child_environment()
        env.pop("CHEMCHI_FAKE_XTB_FAIL", None)
        env.pop("CHEMCHI_FAKE_FUKUI", None)
        zero = subprocess.run([str(script), str(xyz), "--gfn", "2", "--vfukui"],
                              capture_output=True, text=True, env=env)
        check("it prints the block in xtb's format, with zeros when no values are set",
              zero.returncode == 0 and "Fukui functions:" in zero.stdout
              and re.search(r"^\s*1O\s+0\.000\s+0\.000\s+0\.000", zero.stdout, re.M)
              is not None and re.search(r"^\s*3H\s+0\.000\s+0\.000\s+0\.000",
                                         zero.stdout, re.M) is not None,
              f"{zero.returncode} {zero.stdout[-400:]}")
        env["CHEMCHI_FAKE_FUKUI"] = json.dumps([[0.1, 0.2, 0.3],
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
        env["CHEMCHI_FAKE_XTB_FAIL"] = "1"
        failed = subprocess.run([str(script), str(xyz), "--gfn", "2", "--vfukui"],
                                capture_output=True, text=True, env=env)
        check("CHEMCHI_FAKE_XTB_FAIL makes it exit 1",
              failed.returncode == 1 and "abnormal termination" in failed.stdout,
              f"{failed.returncode} {failed.stdout[-300:]}")
        env.pop("CHEMCHI_FAKE_XTB_FAIL", None)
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


def test_the_benchmark_set_lists():  # noqa: PLR0915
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
                          capture_output=True, text=True, env=child_environment())
    try:
        document = json.loads(done.stdout)
    except ValueError:
        document = {}
    check("the listing exits 0", done.returncode == 0, (done.stdout + done.stderr)[-400:])
    check("86 entries, all in scope, 0 out of scope, 29 reactant pairs",
          document.get("summary") == {"entries": 86, "in_scope": 86,
                                      "out_of_scope": 0, "reactant_pairs": 29},
          f"{document.get('summary')}")
    entries = document.get("entries") or []
    out = [entry for entry in entries if entry["scope"] == "out"]
    check("no entry is out of scope",
          out == [],
          f"{len(out)} out of scope")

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
        if (entry["scope"] == "in" and len(entry["smiles"]) > 1
                and len(entry["forming_bonds"]) != 2):
            problems.append(f"{entry['id']}: {len(entry['forming_bonds'])} forming bonds")
        if entry["scope"] == "in" and len(entry["smiles"]) == 1 \
                and entry["forming_bonds"]:
            problems.append(f"{entry['id']}: a one-molecule entry has forming bonds")
        for pair in entry["forming_bonds"]:
            if not set(pair) <= atoms:
                problems.append(f"{entry['id']}: forming bond {pair} names no atom")
            elif any(bond["atoms"] == sorted(pair) and bond["state"] != "formed"
                     for bond in entry["bonds"]):
                problems.append(f"{entry['id']}: forming bond {pair} is not formed")
    check("every entry is balanced, every two-partner entry has two forming bonds, "
          "and a one-molecule entry has none",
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
                          capture_output=True, text=True, env=child_environment())
    lines = text.stdout.splitlines()
    check("the text listing says the counts first and names every entry",
          text.returncode == 0 and lines
          and lines[0].startswith("86 entries: 86 in scope, 0 out of scope; 29 reactant pairs")
          and sum(1 for line in lines if line[:1] == "R") == 86,
          f"{(text.stdout + text.stderr)[:300]}")


def test_the_benchmark_reference_products_keep_the_charge_rule():
    print("\n#404: every in-bounds TS-tools reference product's Charge "
          "separation is no greater than its reactants'")
    import sys
    from pathlib import Path

    from rdkit import Chem

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import listing
    from chemchi.core.candidates import charge_separation

    def separation(side):
        total = 0
        for piece in side.split("."):
            if not piece:
                continue
            molecule = Chem.MolFromSmiles(piece)
            if molecule is not None:
                total += charge_separation(Chem.MolToSmiles(molecule))
        return total

    document = listing.load_set()
    rows = []
    for entry in document["entries"]:
        if entry["scope"] != "in":
            continue
        formed, broken = listing.bond_counts(entry)
        if formed > 2 or broken > 3 or formed + broken > 5:
            continue
        reactants, products = entry["mapped"].split(">>", 1)
        rows.append((entry["id"], separation(reactants), separation(products)))
    check("the default bounds select the 78 reference reactions", len(rows) == 78,
          f"{len(rows)}")
    over = [f"{name}: {products} over {reactants}"
            for name, reactants, products in rows if products > reactants]
    check("every reference product's Charge separation is no greater than its "
          "reactants'", over == [], f"{over[:8]}")
    check("in fact every in-bounds reference measures 0 on both sides",
          all(reactants == 0 and products == 0
              for _name, reactants, products in rows),
          f"{[(name, r, p) for name, r, p in rows if (r, p) != (0, 0)][:8]}")


def test_the_benchmark_set_leaves_the_scenarios_alone():
    print("\n#259: the set's directory is not a scenario, so --list reads the same")
    import subprocess
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    folder = repo / "docs" / "skill-evals"
    runner = folder / "run.py"
    done = subprocess.run([sys.executable, str(runner), "--list"],
                          capture_output=True, text=True, env=child_environment())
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
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, env=child_environment())
    check("--benchmark --list runs with rdkit refused",
          done.returncode == 0 and '"entries": 86' in done.stdout.replace("\n", ""),
          f"{done.returncode} {(done.stdout + done.stderr)[-400:]}")


def test_benchmark_cgr_stays_independent():
    print("\nthe benchmark's own cgr.py is the yardstick: it imports nothing from chemchi")
    import ast
    from pathlib import Path

    def chemchi_imports(source: str) -> list[str]:
        found = []
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                found += [a.name for a in node.names
                          if a.name.split(".")[0] == "chemchi"]
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and (node.module or "").split(".")[0] == "chemchi":
                    found.append(node.module)
        return found

    repo = Path(__file__).resolve().parents[1]
    source = (repo / "docs" / "skill-evals" / "benchmark" / "cgr.py").read_text()
    check("the benchmark's cgr.py has no chemchi import at any depth",
          chemchi_imports(source) == [], f"{chemchi_imports(source)}")
    planted = source + "\n\ndef _late():\n    from chemchi.core import graph\n    return graph\n"
    check("a function-level `from chemchi.core import graph` is found",
          chemchi_imports(planted) == ["chemchi.core"], f"{chemchi_imports(planted)}")
    check("a plain `import chemchi.core.graph` is found",
          chemchi_imports("def f():\n    import chemchi.core.graph\n") == ["chemchi.core.graph"])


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
                               "--out", str(out)], capture_output=True, text=True, env=child_environment())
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
        check("the unimolecular entry is in scope with no inter-partner forming bond",
              unimolecular.get("scope") == "in"
              and unimolecular.get("reason") is None
              and unimolecular.get("forming_bonds") == [], f"{unimolecular}")
        check("its only change is the broken O-O bond",
              states == {((1, 2), "kept"), ((3, 4), "kept"), ((2, 3), "broken")}, f"{states}")

        unbalanced = base / "unbalanced.txt"
        unbalanced.write_text("Z9 [CH3:1][CH2:2]>>[CH3:1][CH2:9]\n")
        refused = subprocess.run([sys.executable, str(converter), str(unbalanced),
                                  "--out", str(base / "refused.json")],
                                 capture_output=True, text=True, env=child_environment())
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
    check("the set files says it is chemchi's own data",
          "chemchi's own data" in document.get("notice", "")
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




def test_the_benchmark_scores_the_solution_barrierless_rule():
    print("\n#282: a barrierless entry's barrierless verdict is a hit, another "
          "entry's is a stage, and a TS's matching IRC is a hit")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        barrierless = bench_entry("T1", BENCH_ATOMS, BENCH_BONDS,
                                   smiles=("CO", "[H][H]"), forming=[[1, 5]])
        barrierless["barrierless"] = True
        barrierless["solvent"] = "water"
        not_barrierless = bench_entry("T2", BENCH_ATOMS, BENCH_BONDS,
                                       smiles=("CO", "[H][H]"), forming=[[1, 5]])
        not_barrierless["barrierless"] = False
        not_barrierless["solvent"] = "water"
        ts_hit = bench_entry("T3", BENCH_ATOMS, BENCH_BONDS,
                              smiles=("CO", "[H][H]"), forming=[[1, 5]])
        ts_hit["barrierless"] = False
        ts_hit["solvent"] = "water"
        setfile = bench_set(root, [barrierless, not_barrierless, ts_hit])

        outcomes = root / "outcomes.jsonl"

        def score(entry, barrierless_tree, name):
            base = root / name
            base.mkdir()
            tree, _ = _bench_plain_tree(base, entry=entry)
            if barrierless_tree:
                bench_opt(tree, "ec-1/opt", BENCH_RC)
                bench_opt(tree, "ec-1/aligned", BENCH_PC)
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
        capture_output=True, text=True, timeout=timeout, env=child_environment())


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
        bench_job(tree, f"partners/{side}", "! XTB", BENCH_RC[:1])
    bench_scan(tree, "ec-1", [-75.0] * 7 + [-74.9] + [-75.0] * 8)
    bench_ts(tree, "ec-1/ts", BENCH_RC, amplitudes={
        6: [-0.30, 0.0, 0.0, 0.20, 0.0, 0.0, 0.20, 0.0, 0.0, 0.10, 0.0, 0.0,
            0.50, 0.0, 0.0]})
    bench_opt(tree, "ec-1/ts/RC", BENCH_RC)
    bench_opt(tree, "ec-1/ts/PC", BENCH_PC)
    if entry is None:
        entry = bench_entry(entry_id, BENCH_ATOMS, BENCH_BONDS,
                             smiles=("CO", "[H][H]"), forming=[[1, 5]])
    bench_write_set(tree, "ec-1", entry)
    return tree, entry


def test_the_benchmark_scores_a_plain_hit():
    print("\n#260: a passing TS whose RC-to-PC changes are the entry's is a hit")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree, entry = _bench_plain_tree(root)
        setfile = bench_set(root, [entry])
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
    entry = bench_entry(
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
            bench_job(tree, f"partners/{side}", "! XTB", atoms[:1])
        bench_scan(tree, "ec-1", [-75.0] * 7 + [-74.9] + [-75.0] * 8, pair=(1, 3),
                    atoms=atoms)
        bench_ts(tree, "ec-1/ts", tree_rc,
                  amplitudes={6: [0.0, 0.0, 0.0, 0.30, 0.0, 0.0, 0.0, 0.0, 0.0,
                                  0.50, 0.0, 0.0]})
        bench_opt(tree, "ec-1/ts/RC", tree_rc)
        bench_opt(tree, "ec-1/ts/PC", tree_pc)
        bench_write_set(tree, "ec-1", entry)
        setfile = bench_set(root, [entry])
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
    entry = bench_entry(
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
        setfile = bench_set(root, [entry])
        tree, = [root / "tree"]
        tree.mkdir()
        for side in ("a", "b"):
            bench_job(tree, f"partners/{side}", "! XTB", atoms[:1])
        bench_scan(tree, "ec-1", [-75.0] * 7 + [-74.9] + [-75.0] * 8, pair=(2, 5),
                    atoms=atoms)
        # The moving hydrogen is atom 2 in the tree's numbering (H2 leaving
        # C0 for C4), and atom 5 (H6) leaving C4 for C0.
        moved = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0), ("H", 3.91, 0.0, 0.0),
                 ("C", 5.00, 0.0, 0.0), ("H", 6.09, 0.0, 0.0), ("H", -1.09, 0.0, 0.0)]
        bench_ts(tree, "ec-1/ts", atoms, amplitudes={
            6: [0.5, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                0.0, 0.0, 0.0, 0.5, 0.0, 0.0]})
        bench_opt(tree, "ec-1/ts/RC", atoms)
        bench_opt(tree, "ec-1/ts/PC", moved)
        bench_write_set(tree, "ec-1", entry)
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree), "--entry",
                          "D1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("the right atoms moving is a hit although the product graph is the "
              "reactant graph", result.get("verdict") == "hit",
              f"{result} {done.stderr[-300:]}")

        # The PC is the RC with no bond change: another reaction, changes listed.
        bench_opt(tree, "ec-1/ts/PC", atoms)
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
        held = list(BENCH_RC)
        held[4] = ("H", 2.26, 0.75, 0.0)
        bench_opt(tree, "ec-1/ts/RC", held)
        bench_opt(tree, "ec-1/ts/PC", BENCH_PC)
        setfile = bench_set(root, [entry])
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
        setfile = bench_set(root, [entry])
        bench_ts(tree, "ec-1/ts", BENCH_RC, imaginary=(-150.0, -90.0))
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("two imaginary modes fail the gate",
              result.get("verdict") == "gate failed", f"{result}")

        # More than 8 atoms, with both pair atoms out of the top 8: nine other
        # atoms move more than either of them.
        atoms = list(BENCH_RC) + [("He", 10.0 + 2.0 * index, 0.0, 0.0)
                                   for index in range(9)]
        bench_job(tree, "partners/c", "! XTB", atoms[:1])
        tree / "ec-1/ts" / "job.out"
        bench_ts(tree, "ec-1/ts", atoms, amplitudes={
            6: [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                0.0, 0.0, 0.0] + [0.9, 0.0, 0.0] * 9})
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("a mode whose top 8 lacks a pair atom fails the gate",
              result.get("verdict") == "gate failed", f"{result}")

        # A hydrogen transfer: the set's hydrogen (4) carries the mode, and
        # its carbon partner barely moves, below the nine He atoms (#284).
        bench_ts(tree, "ec-1/ts", atoms, amplitudes={
            6: [0.01, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                1.0, 0.0, 0.0] + [0.3, 0.0, 0.0] * 9})
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("a mode led by a hydrogen the set moves passes the gate",
              result.get("verdict") == "hit", f"{result}")
        # The same, led by H2, a hydrogen no change of the set names.
        bench_ts(tree, "ec-1/ts", atoms, amplitudes={
            6: [0.01, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                0.0, 0.0, 0.0] + [0.3, 0.0, 0.0] * 9})
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("a mode led by a hydrogen outside the set still fails the gate",
              result.get("verdict") == "gate failed", f"{result}")

        # A second imaginary mode under 50 cm-1 is a soft mode, as at the
        # endpoints: the TS is judged by its one stiff mode (#284).
        bench_ts(tree, "ec-1/ts", BENCH_RC, imaginary=(-150.0, -14.0), amplitudes={
            6: [-0.30, 0.0, 0.0, 0.20, 0.0, 0.0, 0.20, 0.0, 0.0, 0.10, 0.0, 0.0,
                0.50, 0.0, 0.0]})
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("one stiff mode beside a -14 cm-1 soft mode passes the gate",
              result.get("verdict") == "hit", f"{result}")

        # No frequency block at all.
        bench_ts(tree, "ec-1/ts", BENCH_RC, block=False)
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("a TS with no frequency block fails the gate",
              result.get("verdict") == "gate failed", f"{result}")


def _bench_staged_entry(formed=1, entry_id="T1"):
    """The plain system's entry with `formed` formed bonds: the first is the
    Reacting pair, C0-H4; the second is O1-H4."""
    bonds = [bond for bond in BENCH_BONDS if bond[2] != "formed"]
    forming = [[1, 5]][:formed]
    bonds = bonds + [(1, 5, "formed")]
    if formed > 1:
        forming.append([2, 5])
        bonds.append((2, 5, "formed"))
    return bench_entry(entry_id, BENCH_ATOMS, bonds, smiles=("CO", "[H][H]"),
                        forming=forming)


def _bench_push_fallback(tree, entry, energies=None, aligned=-75.02,  # noqa: PLR0913
                         source=BENCH_RC, target=BENCH_PC):
    """A matched Target complex, a NEB-TS that fails the gate, and a push
    profile of S and s1..s6 whose energies `energies` gives (the default
    rises to its last step)."""
    bench_opt(tree, "ec-1/aligned", source, energy=aligned)
    bench_opt(tree, "ec-1/target", target)
    bench_ts(tree, "ec-1/ts", source, imaginary=(-150.0, -90.0))
    if energies is None:
        energies = [-75.01 + index * 0.01 for index in range(6)]
    for step, energy in enumerate(energies, 1):
        bench_opt(tree, f"ec-1/push/s{step}", source, energy=energy)
    return tree




def test_the_benchmark_keeps_the_old_chains_stage_rules():
    print("\n#313, #438: the replaced chain's EC stage classification and stage "
          "names live in the benchmark, beside the scorer that asks them")
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import scorer, stages


    source = (repo / "docs" / "skill-evals" / "benchmark" / "scorer.py").read_text()
    check("scorer.py defines no EC stage classification of its own",
          "def _ec_stage" not in source and "def reacted_changes" not in source,
          "scorer.py still defines its own stage logic")
    check("the scorer's classification and stage names are the benchmark's",
          getattr(scorer, "ec_stage", None) is stages.ec_stage
          and getattr(scorer, "STAGES", None) is stages.STAGES
          and getattr(scorer, "rank", None) is stages.rank,
          f"{getattr(scorer, 'ec_stage', None)} {getattr(scorer, 'STAGES', None)}")
    modules = (pot_folder, pot_grid, pot_records, pot_step_route,
               pot_shared, pot_species, pot_status)
    found = [(module.__name__, name) for module in modules
             for name in ("ec_stage", "rank") if hasattr(module, name)]
    check("the package no longer defines them", not found, f"{found}")
    check("not finished is a line, not a stage, and ranks below every stage",
          stages.NOT_FINISHED not in stages.STAGES
          and stages.rank(stages.NOT_FINISHED)
          < min(stages.rank(stage) for stage in stages.STAGES),
          f"{stages.rank(stages.NOT_FINISHED)}")

def _bench_fallback_tree(root, entry, energies, target_atoms, aligned=-75.02,  # noqa: PLR0913
                         passed=False):
    """A tree whose Target complex matched, whose NEB-TS passed or failed its
    gate, and whose push steps carry `energies`."""
    tree = root / "tree"
    tree.mkdir(parents=True)
    bench_chain_ready(tree, entry, aligned=2.00, target=None)
    bench_opt(tree, "c1/ec-1/aligned", bench_pair_atoms(2.00), energy=aligned)
    bench_opt(tree, "c1/ec-1/target", target_atoms)
    for step, energy in enumerate(energies, 1):
        bench_opt(tree, f"c1/ec-1/push/s{step}", bench_pair_atoms(1.52),
                   energy=energy)
    if passed:
        bench_ts(tree, "c1/ec-1/ts", bench_pair_atoms(1.52),
                  amplitudes=BENCH_TS_MODE)
    else:
        bench_ts(tree, "c1/ec-1/ts", bench_pair_atoms(1.52),
                  imaginary=(-150.0, -90.0))
    return tree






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
        entry = bench_entry("G1", atoms, bonds, smiles=("CO", "[H][H]"),
                             forming=[[1, 5]])
        tree = root / "tree"
        tree.mkdir()
        for side in ("a", "b"):
            bench_job(tree, f"partners/{side}", "! XTB", BENCH_RC[:1])
        bench_scan(tree, "ec-1", [-75.0] * 7 + [-74.9] + [-75.0] * 8)
        bench_write_set(tree, "ec-1", entry)
        # Atom 1 (O) and atom 2 (H) move; the set's broken bond is 1-2.
        bench_ts(tree, "ec-1/ts", BENCH_RC, amplitudes={
            6: [0.0, 0.0, 0.0, 0.5, 0.0, 0.0, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0,
                0.0, 0.0, 0.0]})
        bench_opt(tree, "ec-1/ts/RC", BENCH_RC)
        bench_opt(tree, "ec-1/ts/PC", BENCH_RC)
        setfile = bench_set(root, [entry])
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
        bench_opt(tree, "ec-1/aligned", BENCH_RC)
        bench_opt(tree, "ec-1/target", BENCH_PC)
        # The NEB path's frames: the highest image is the last, so the path
        # reaches the product with no maximum. Every energy is written here.
        trajectory = "".join(
            bench_frame(BENCH_RC, f"E {-75.00 - 0.01 * index:.2f} frame")
            for index in range(3))
        (tree / "ec-1" / "ts" / "job_MEP_trj.xyz").write_text(trajectory)
        out = tree / "ec-1" / "ts" / "job.out"
        out.write_text(out.read_text()
                       + "Current trajectory will be written to      .... "
                         "job_MEP_trj.xyz\n")
        setfile = bench_set(root, [entry])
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
        setfile = bench_set(root, [entry])
        bench_opt(tree, "ec-1/ts/PC", BENCH_PC,
                   values=[0.0] * 6 + [-40.0] + [30.0 + index for index in range(8)])
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("a PC whose only imaginary mode is -40 cm-1 scores, as a soft mode",
              result.get("verdict") == "hit", f"{result}")
        bench_opt(tree, "ec-1/ts/PC", BENCH_PC,
                   values=[0.0] * 6 + [-80.0] + [30.0 + index for index in range(8)])
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("a PC with a -80 cm-1 mode and no -2 is endpoints failed",
              result.get("verdict") == "endpoints failed", f"{result}")
        bench_opt(tree, "ec-1/ts/PC-2", BENCH_PC)
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("a clean PC-2 is what scores", result.get("verdict") == "hit", f"{result}")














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
        setfile = bench_set(root, [entry])
        bench_job(tree, "partners/b", "! XTB", BENCH_RC[:1], mult=3)
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile))
        check("a multiplicity the set disagrees with is built failed, both named",
              "T1  built failed" in done.stdout and "multiplicity 3 (chemchi)" in done.stdout
              and "1 (set)" in done.stdout, done.stdout[-400:])

        import shutil
        shutil.rmtree(tree / "partners" / "b")
        bench_job(tree, "partners/a", "! XTB", BENCH_RC[:1])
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
        setfile = bench_set(root, [entry])
        (tree / "run.json").write_text(json.dumps({"limit": "ec-1/ts"}))
        # No TS passes, so the limit is the run's outcome.
        bench_ts(tree, "ec-1/ts", BENCH_RC, block=False)
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("the limit is the verdict, naming the job",
              result.get("verdict") == "limit" and result.get("job") == "ec-1/ts",
              f"{result}")
        bench_ts(tree, "ec-1/ts", BENCH_RC, amplitudes={
            6: [-0.30, 0.0, 0.0, 0.20, 0.0, 0.0, 0.20, 0.0, 0.0, 0.10, 0.0, 0.0,
                0.50, 0.0, 0.0]})
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("a hit already in the tree wins over the limit",
              result.get("verdict") == "hit", f"{result}")


def test_the_benchmark_scores_out_of_scope():
    print("\n#260: an explicitly out-of-scope entry is reported with its reason, "
          "and no tree read")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    entry = bench_entry("U1", [(1, "C", 0), (2, "H", 0)],
                         [(1, 2, "kept")], smiles=("C", "O"), scope="out",
                         reason="no intermolecular forming bond")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setfile = bench_set(root, [entry])
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(root / "nowhere"),
                          "--entry", "U1", "--set", str(setfile))
        check("the verdict is out of scope with its reason",
              "U1  out of scope: no intermolecular forming bond" in done.stdout,
              done.stdout[-300:])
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
        setfile = bench_set(root, [entry])
        outcomes = root / "outcomes.jsonl"
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile),
                          "--outcomes", str(outcomes))
        check("the first scoring writes the store", done.returncode == 0
              and len(outcomes.read_text().splitlines()) == 1, done.stdout[-300:])
        # Make the tree a miss: the store's verdict must stand.
        bench_ts(tree, "ec-1/ts", BENCH_RC, imaginary=(-150.0, -90.0))
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "T1", "--set", str(setfile),
                          "--outcomes", str(outcomes))
        check("the second scoring prints the stored verdict as finished",
              "T1  hit" in done.stdout and "(finished, not re-scored)" in done.stdout,
              done.stdout[-400:])
        check("the store still holds one line", len(outcomes.read_text().splitlines()) == 1,
              outcomes.read_text())


def test_the_benchmark_scores_every_entry_from_bonds():  # noqa: C901, PLR0915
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
            # that neither end is bonded to in the RC or the PC. A
            # one-molecule entry has no inter-partner formed bond to move.
            formed = [bond for bond in entry["bonds"] if bond["state"] == "formed"]
            if not formed:
                continue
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
    # by chemchi's rule; 1-2 at 1.25 x = 1.900 A is not.
    atoms = [("C", 0.0, 0.0, 0.0), ("C", 1.748, 0.0, 0.0)]
    entry = bench_entry("B1", [(1, "C", 0), (2, "C", 0)],
                         [(1, 2, "formed")], smiles=("[C]", "[C]"),
                         forming=[[1, 2]])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree = root / "tree"
        tree.mkdir()
        for side in ("a", "b"):
            bench_job(tree, f"partners/{side}", "! XTB", atoms[:1])
        bench_scan(tree, "ec-1", [-75.0] * 7 + [-74.9] + [-75.0] * 8, pair=(0, 1),
                    atoms=atoms)
        bench_ts(tree, "ec-1/ts", atoms, amplitudes={
            6: [0.4, 0.0, 0.0, 0.4, 0.0, 0.0]})
        far = [("C", 0.0, 0.0, 0.0), ("C", 1.900, 0.0, 0.0)]
        bench_write_set(tree, "ec-1", entry)
        bench_opt(tree, "ec-1/ts/RC", far)
        bench_opt(tree, "ec-1/ts/PC", atoms)
        done = subprocess.run([sys.executable, "-m", "chemchi", "--root", str(tree),
                               "connectivity", "ec-1/ts/PC", "--list", "--json"],
                              capture_output=True, text=True,
                              env=child_environment(checkout=repo))
        document = _bench_json(done) or {}
        check("chemchi reads the 1.15 contact as a bond and the 1.25 one as none",
              sorted(tuple(sorted(bond["atoms"])) for bond in document.get("current", []))
              == [(0, 1)], f"{(done.stdout + done.stderr)[-300:]}")
        setfile = bench_set(root, [entry])
        done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                          "--entry", "B1", "--set", str(setfile), "--json")
        result = ((_bench_json(done) or {}).get("entries") or [{}])[0]
        check("the verdict follows chemchi's reading",
              result.get("verdict") == "hit", f"{result}")


def test_the_benchmark_writes_the_record():
    print("\n#261: the record counts the funnel, the stages and the tables from a store")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]

    def entry(entry_id, pair_key, smiles, bonds, forming, scope="in", reason=None):  # noqa: PLR0913
        atoms = [(1, "C", 0), (2, "O", 0), (3, "H", 0), (4, "H", 1)]
        return bench_entry(entry_id, atoms, bonds, smiles=smiles, forming=forming,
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
        setfile = bench_set(root, entries)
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
    entries = [bench_entry(name, atoms, bonds, smiles=("CO", "[H][H]"),
                            forming=[[1, 3]]) for name in ("H1", "S1", "O1")]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setfile = bench_set(root, entries)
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
    entries = [bench_entry(name, atoms, bonds, smiles=("CO", "[H][H]"),
                            forming=[[1, 3]]) for name in stages]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setfile = bench_set(root, entries)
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
        check("the stages account for all 86 entries, 27 not applicable and none "
              "out of scope",
              sum(counts.values()) == 86 and counts["out of scope"] == 0
              and counts["not applicable"] == 27, f"{counts}")
        check("the 27 one-molecule entries are listed as not applicable",
              len(record["not_applicable"]) == 27
              and record["out_of_scope"] == []
              and any(row["entry"] == "R33" and row["reason"]
                      for row in record["not_applicable"]),
              f"{record['not_applicable'][:2]}")
        check("the pair table has 29 rows",
              len(record["pairs"]) == 29, f"{len(record['pairs'])}")
        check("the procedure funnel starts at 86 in scope",
              record["arms"]["procedure"]["funnel"]["in scope"] == 86,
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
    two_partner = [entry for entry in in_scope if len(entry["smiles"]) > 1]
    stages = list(scorer.STAGES)
    expected = {name: 0 for name in stages}
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        outcomes = base / "outcomes.jsonl"
        lines = []
        for number, entry in enumerate(two_partner):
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
        check("the stage table still accounts for all 86 entries, 27 not applicable",
              sum(counts.values()) == 86 and counts["not applicable"] == 27,
              f"{counts}")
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
            bench_entry("T1", BENCH_ATOMS, BENCH_BONDS, smiles=("CO", "[H][H]"),
                         forming=[[1, 5]]),
            bench_entry("T2", BENCH_ATOMS, BENCH_BONDS, smiles=("CO", "[H][H]"),
                         forming=[[1, 5]]),
            bench_entry("T3", BENCH_ATOMS, BENCH_BONDS, smiles=("CO", "[H][H]"),
                         forming=[[1, 5]]),
        ]
        setfile = bench_set(base, entries)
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
        return {"header": {"chemchi revision": revision, "date": date},
                "arms": {"procedure": {"funnel": funnel, "stages": stages}}}

    def write_outcomes(path, revision, date):
        path.write_text(json.dumps({"header": {
            "chemchi_revision": revision, "date": date,
            "pot_revision": "abc1234", "orca": "6.1.1", "xtb": "6.7.1",
            "crest": "3.0.2", "driver": "the procedure arm (no model)",
            "cores": 8, "limit_hours": 12.0}}) + "\n")

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        setfile = bench_set(base, [bench_entry(
            "T1", BENCH_ATOMS, BENCH_BONDS, smiles=("CO", "[H][H]"),
            forming=[[1, 5]])])
        out = base / "out"
        (out / "records" / "d5d6dcf").mkdir(parents=True)
        aad = old_record("d5d6dcf", "2026-10-26",
                         {"in scope": 59, "built": 58, "a coarse barrier": 33,
                          "a passing TS": 29, "hit": 2},
                         {"hit": 2, "no barrier": 25, "another reaction": 6})
        aad_bytes = json.dumps(aad, indent=1).encode()
        (out / "records" / "d5d6dcf" / "record.json").write_bytes(aad_bytes)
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
              (out / "records" / "d5d6dcf" / "record.json").read_bytes() == aad_bytes,
              "d5d6dcf changed")
        text = (out / "record.md").read_text()
        section = text.split("## Earlier records", 1)[1].split("\n## ", 1)[0]
        header = next(line for line in section.splitlines() if line.startswith("|"))
        check("the table has this record then abc1234 then d5d6dcf",
              header == "| row | this record | abc1234 | d5d6dcf |", header)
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
              == ["abc1234", "d5d6dcf"],
              f"{sorted(path.name for path in (out / 'records').iterdir())}")


def test_the_benchmark_record_shows_8902737_before_d5d6dcf():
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
    zero = folder / "records" / "8902737" / "record.json"
    source = zero if zero.is_file() else folder / "record.json"
    document = json.loads(source.read_text())
    check("the 8902737 record was found, top-level or under records/",
          (document.get("header") or {}).get("chemchi revision") == "8902737",
          f"{source} {(document.get('header') or {}).get('chemchi revision')}")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out"
        (out / "records" / "8902737").mkdir(parents=True)
        (out / "records" / "d5d6dcf").mkdir(parents=True)
        shutil.copy(source, out / "records" / "8902737" / "record.json")
        shutil.copy(folder / "records" / "d5d6dcf" / "record.json",
                    out / "records" / "d5d6dcf" / "record.json")
        current = record.build(listing.load_set(), [], {})
        headers, rows = record.earlier_table(current, record.earlier_records(out))
        check("8902737's column comes before d5d6dcf's, the same date and a later "
              "commit", headers == ["row", "this record", "8902737", "d5d6dcf"],
              f"{headers}")
        table = {row[0]: row for row in rows}
        check("hit is 0 here, 9 from 8902737 and 2 from d5d6dcf",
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
        entry = bench_entry("S1", BENCH_ATOMS, BENCH_BONDS,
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
        headline_json.write_text(json.dumps({"header": {"chemchi revision": "d5d6dcf"}}))
        records = benchmark / "records"
        records_before = sorted(str(path.relative_to(records))
                                for path in records.rglob("*"))
        outcomes = base / "outcomes.jsonl"
        outcomes.write_text(
            json.dumps({"header": {"chemchi revision": "deadbee"}}) + "\n"
            + json.dumps({"arm": "procedure", "entry": "S1",
                          "pair_key": "CO.[H][H]", "reacting_pair": [0, 4],
                          "tree": str(base / "t"), "verdict": "hit",
                          "stage": "hit", "target": True, "wall_s": 1.0}) + "\n")

        def run(*argv):
            return subprocess.run([sys.executable, str(evals / "run.py"),
                                   "--benchmark", *argv],
                                  capture_output=True, text=True, timeout=300, env=child_environment())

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
              == json.dumps({"header": {"chemchi revision": "d5d6dcf"}})
              and sorted(str(path.relative_to(records))
                         for path in records.rglob("*")) == records_before,
              f"{sorted(str(path.relative_to(records)) for path in records.rglob('*'))}")

        reactions = json.loads((benchmark / "reactions.json").read_text())
        first = next(item for item in reactions["entries"] if item["scope"] == "in")
        reactions_store = base / "reactions.jsonl"
        reactions_store.write_text(
            json.dumps({"header": {"chemchi revision": "deadbee"}}) + "\n"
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
        fields = ("date", "chemchi revision", "pot.md revision", "the set's commit",
                  "ORCA", "xtb", "CREST", "driver and model", "cores",
                  "wall-clock limit per run", "solvent")
        missing = [field for field in fields if f"- {field}:" not in text]
        check("the header names every field", not missing, f"{missing}")
        check("and a line run without --development has no line row",
              "- line:" not in text, text[:600])
        check("the header carries the set's commit and the pot.md revision",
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
        setfile = bench_set(root, [entry])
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
        solution_entry = bench_entry("T1", BENCH_ATOMS, BENCH_BONDS,
                                      smiles=("CO", "[H][H]"), forming=[[1, 5]])
        solution_entry["solvent"] = "water"
        solution_entry["barrierless"] = False
        solution_set = bench_set(solution, [solution_entry])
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
        bench_entry("A1", atoms, [(1, 2, "kept"), (2, 3, "formed")],
                     smiles=("CO", "O"), forming=[[2, 3]]),
        bench_entry("A2", atoms, [(1, 2, "kept"), (1, 3, "formed")],
                     smiles=("CO", "O"), forming=[[1, 3]]),
        bench_entry("A3", atoms, [(1, 2, "kept"), (2, 4, "formed")],
                     smiles=("CO", "O"), forming=[[2, 4]]),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setfile = bench_set(root, entries)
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
    (job / "job.toml").write_text(BENCH_CREST_TOML)
    (job / "job.xyz").write_text(bench_xyz([("C", 0.0, 0.0, 0.0),
                                             ("H", 1.09, 0.0, 0.0)]))
    (job / "job.out").write_text(BENCH_CREST_LOG.replace("COUNT", str(count)))
    (job / "crest_conformers.xyz").write_text("".join(
        bench_frame([("C", 0.0, 0.0, 0.4 * index),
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
        "# chemchi draft: ec-1/ts \u00b7 cycle 2\n! XTB IRC\n"
        "%irc MaxIter 20\n  Direction both\nend\n* xyzfile 0 1 start.xyz\n")
    (job / "job.out").write_text(BENCH_IRC_OUT)
    frames = [bench_pair_atoms(distance) for distance in distances]
    (job / "start.xyz").write_text(bench_frame(frames[3], "the TS geometry"))
    (job / "job_IRC_Full_trj.xyz").write_text("".join(
        bench_frame(atoms, "IRC frame") for atoms in frames))
    (job / "job_IRC_F_trj.xyz").write_text("".join(
        bench_frame(atoms, "IRC forward") for atoms in frames[3:]))
    (job / "job_IRC_B_trj.xyz").write_text("".join(
        bench_frame(atoms, "IRC backward") for atoms in frames[:3]))
    return job


def _bench_docker_job(tree, structure=2):
    """A finished one-guest DOCKER job at `ec`, built by the suite's own
    docker job: `energies` names structure 2 as `job.docker.xyz`, and the
    input carries the EC atoms the plan reads."""
    from pathlib import Path

    job = one_guest_docker_job(Path(tree) / "ec")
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
    return bench_entry(entry_id, BENCH_ATOMS, bonds,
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
        setfile = bench_set(base, [first, second])

        def score(entry, tree):
            done = _bench_cli(repo, "--benchmark", "--score-tree", str(tree),
                              "--entry", entry, "--set", str(setfile), "--json")
            document = _bench_json(done) or {}
            return (document.get("entries") or [{}])[0]

        (base / "b").mkdir()
        (base / "c").mkdir()
        # A tree whose TS does B's reaction: H4 ends on the oxygen.
        sibling_tree, _entry = _bench_plain_tree(base / "b")
        bench_opt(sibling_tree, "ec-1/ts/PC",
                   BENCH_RC[:4] + [("H", 1.30, -1.09, 0.0)])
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
        bench_opt(neither_tree, "ec-1/ts/RC",
                   BENCH_RC[:4] + [("H", 1.30, -1.09, 0.0)])
        result = score("A", neither_tree)
        check("a TS that matches no entry of the pair names no sibling",
              result.get("verdict") == "another reaction"
              and result.get("sibling") is None, f"{result}")


def test_the_benchmark_arm_lists_its_runs():
    print("\n#276: --dry plans one run per two-partner entry, sharing a run only "
          "for isomorphic reference CGRs")
    import collections
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    done = _bench_arm(repo)
    check("the dry mode exits 0", done.returncode == 0,
          (done.stdout + done.stderr)[-500:])
    runs = _bench_runs(done.stdout)
    check("the set's 59 two-partner in-scope entries make 56 runs",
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
    two_partner = {entry["id"] for entry in document["entries"]
                   if entry["scope"] == listing.IN_SCOPE
                   and len(entry["smiles"]) > 1}
    one_molecule = {entry["id"] for entry in document["entries"]
                    if entry["scope"] == listing.IN_SCOPE
                    and len(entry["smiles"]) == 1}
    check("every two-partner in-scope entry is served by exactly one run, and no "
          "one-molecule entry is",
          set(served) == two_partner and set(served.values()) == {1}
          and not (set(served) & one_molecule),
          f"{sorted(two_partner - set(served))} {sorted(set(served) - two_partner)} "
          f"{collections.Counter(served.values())}")
    check("no entry fails to build",
          not any("built failed" in line for line in done.stdout.splitlines()),
          f"{[line for line in done.stdout.splitlines() if 'built failed' in line][:2]}")




def test_the_benchmark_explores_a_one_molecule_entry_as_one_partner():
    print("\n#394: --given explore plans R33 with one partner and the "
          "one-molecule route, never a mapped or product set")
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    done = _bench_arm(repo, "--given", "explore", "--entries", "R33")
    text = done.stdout + done.stderr
    check("one exploration run is planned for R33",
          done.returncode == 0 and "# 1 exploration" in done.stdout
          and "# explore 1: CC=O" in done.stdout, text[-500:])
    check("the propose line names one partner",
          "chemchi pot propose partners/A --enumerate --out step.json"
          in done.stdout and "partners/B" not in done.stdout, text[-500:])
    check("the mapped and product lines are not planned",
          "--mapped" not in done.stdout and "--product" not in done.stdout,
          f"{[line for line in done.stdout.splitlines() if '--mapped' in line or '--product' in line][:2]}")
    check("the two explore tiers are planned beside it",
          "--plan-only" in done.stdout
          and "--ceiling 1000" in done.stdout
          and "chemchi pot ts " in done.stdout, done.stdout[-600:])
    plan = next((line for line in done.stdout.splitlines()
                 if "--plan-only" in line), "")
    check("the plan consents to every partner's conformer search, so a "
          "flexible partner is not refused",
          "--crest-ok all" in plan, plan)


def test_the_benchmark_mapped_arms_leave_r33_not_applicable():
    print("\n#394: the mapped-set and given-product arms plan no run for a "
          "one-molecule entry")
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    for given in ("set", "product"):
        done = _bench_arm(repo, "--given", given, "--entries", "R33")
        text = done.stdout + done.stderr
        check(f"the {given} arm plans 0 runs for R33",
              done.returncode == 0 and done.stdout.splitlines()[:1] == ["# 0 runs"]
              and "R33" not in done.stdout, text[-400:])


def test_the_benchmark_plans_r33_with_a_pool_line_and_no_dock():
    print("\n#394: the exploration arm's dry plan for an R33 one-molecule "
          "folder prints the pool line and no dock line")
    import subprocess
    import sys
    import tempfile
    from pathlib import Path


    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = one_molecule_rigid_folder(root, smiles="CC=O")
        code, out, err = one_molecule_plan(root, folder)
        plan = (plan_doc(folder)
                if (plan_doc(folder) is not None) else {})
        check("the plan exits 0 with the ETKDG pool line",
              code == 0 and any(line.startswith("pool A: etkdg · ")
                                for line in out.splitlines()),
              f"{code} {out!r} {(err or '')[-400:]}")
        check("it prints no dock line and writes no dock/ folder",
              not any(line.startswith("dock") for line in out.splitlines())
              and not (folder / "dock").exists(),
              f"{out!r} {sorted(path.name for path in folder.iterdir())}")
        check("the plan names the ETKDG pool",
              plan.get("pool") == {"A": {"source": "etkdg"}},
              f"{plan.get('pool')}")
        dry = subprocess.run(
            [sys.executable, str(repo / "docs" / "skill-evals" / "run.py"),
             "--benchmark", "--arm", "procedure", "--dry", "--given", "explore",
             "--entries", "R33", "--tree", str(folder)],
            capture_output=True, text=True, env=child_environment())
        text = dry.stdout + dry.stderr
        check("the arm's dry plan prints the pool line and no dock line",
              dry.returncode == 0 and "pool A: etkdg · " in dry.stdout
              and not any(line.startswith("dock") for line in dry.stdout.splitlines()),
              f"{dry.returncode} {text[-500:]}")


def test_the_benchmark_arm_reads_bonds_like_connectivity():
    print("\n#262: the arm's bond reading of a geometry equals connectivity's")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    import sys
    sys.path.insert(0, str(repo / "docs" / "skill-evals"))
    from benchmark import arm as procedure

    # 1.15 and 1.25 times the C-H Cordero sum (0.76 + 0.31 = 1.07 A): a bond
    # and no bond, by chemchi's own rule.
    atoms = [("C", 0.0, 0.0, 0.0),
             ("H", 1.15 * 1.07, 0.0, 0.0),
             ("H", -1.25 * 1.07, 0.0, 0.0)]
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "tree"
        tree.mkdir()
        job = bench_job(tree, "opt", "! XTB Opt", atoms)
        (job / "job.out").write_text(bench_out(atoms))
        (job / "job.xyz").write_text(bench_xyz(atoms))
        code, document, err = run_json(["--root", str(tree), "--liveness", "mtime",
                                     "--no-cache", "connectivity", "opt", "--list"])
        current = sorted(tuple(sorted(bond["atoms"]))
                         for bond in (document or {}).get("current", []))
        reading = sorted(tuple(sorted(pair)) for pair in
                         procedure.bonds(procedure.parse_xyz(
                             (job / "job.xyz").read_text())))
        check("connectivity reads the 1.15 contact as a bond and the 1.25 as none",
              code == 0 and current == [(0, 1)], f"{code} {document} {err}")
        check("the arm's reading of the same geometry is connectivity's",
              reading == current, f"{reading} vs {current}")


























def test_the_benchmark_arm_lines_run_past_argument_checking():  # noqa: C901, PLR0912, PLR0915
    print("\n#262: every line --dry prints for R4 and R75 runs past argparse")
    import json
    import re
    import shlex
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    values = {"END": "1.4000", "START": "2.1000", "K": "5", "N": "6", "P": "1",
              "G": "1", "IRC_RC_POINT": "2", "IRC_PC_POINT": "8", "MODE": "6",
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
        # A handler's own refusal of the line's arguments: `chemchi:` and
        # exit 2, as `--guest-points` on a job with no path prints. A
        # missing job is the synthetic tree's, not the line's arguments.
        return "chemchi:" in text and "no such job" not in text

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
            shown = subprocess.run(["chemchi", "show", job, "--json"], cwd=tree,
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

    one = bench_pair_entry("S2", BENCH_METHANE, BENCH_METHANE,
                            [[1, 6]], ("C", "C"))
    one["mapped"] = "[CH4:1].[CH4:2]>>[CH3:1][CH3:2]"
    one_set = bench_set(Path(tempfile.mkdtemp()), [one])
    cases = [("R4", ()), ("R75", ()), ("S2", ("--set", str(one_set))),
             ("R4", ("--given", "explore")), ("R1", ("--given", "product")),
             ("R4", ("--given", "set"))]

    problems, focus, solvent = [], [], []
    with bench_chemchi_on_path(repo, None) as env:
        for entry_id, extra in cases:
            done = _bench_arm(repo, "--entries", entry_id, *extra)
            check(f"{entry_id}'s plan is printed", done.returncode == 0,
                  (done.stdout + done.stderr)[-400:])
            plans, current = [], None
            for line in done.stdout.splitlines():
                if line.startswith(("# run ", "# explore ")):
                    current = []
                    plans.append(current)
                elif current is not None and (line.startswith("chemchi ")
                                              or line.startswith("mkdir ")):
                    current.append(fill(line))
            check(f"{entry_id} prints at least one run's lines", plans and plans[0],
                  done.stdout[:200])
            for lines in plans:
                for line in lines:
                    if not line.startswith("chemchi "):
                        continue
                    if line.split()[1] in (
                            "new", "derive", "dock", "displace", "run") \
                            and "--no-focus" not in line:
                        focus.append(f"{entry_id}: {line}")
                    if ("--solvent" in line and "--solvent none" not in line) \
                            or "ALPB(" in line:
                        solvent.append(f"{entry_id}: {line}")
            for number, lines in enumerate(plans, 1):
                with tempfile.TemporaryDirectory() as tmp:
                    tree = Path(tmp) / "tree"
                    tree.mkdir()
                    for line in lines:
                        if line.startswith("mkdir "):
                            subprocess.run(shlex.split(line), cwd=tree, check=False, env=child_environment())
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
        with bench_chemchi_on_path(repo, tree) as env:
            wrong = subprocess.run("chemchi measure ts/irc 0 1 --point -2 --measure",
                                   shell=True, cwd=tree, env=env,
                                   capture_output=True, text=True, timeout=60)
        check("the check sees a wrong flag: --measure is not a measure option",
              usage_failure(wrong), f"{wrong.returncode} {wrong.stderr[-200:]}")
        with bench_chemchi_on_path(repo, tree) as env:
            subprocess.run("mkdir -p partners", shell=True, cwd=tree, check=True, env=child_environment())
            for name in ("A", "B"):
                subprocess.run(f"chemchi new --smiles 'C' --no-focus --draft partners/{name}",
                               shell=True, cwd=tree, env=env, capture_output=True,
                               text=True, timeout=120)
            refusal = subprocess.run(
                "chemchi dock --orca-docker partners/A partners/B "
                "--host-atom 0 --guest-atom 0 --guest-points 1,2,3 "
                "--no-focus --draft ec-2",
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
                f'echo "{name} $@" >> "$CHEMCHI_TEST_CALLS"\n'
                'if [ "$1" = "--version" ]; then\n'
                f'  echo "{name} version 1.0 (fake)"\n'
                "  exit 0\n"
                "fi\n"
                "exit 0\n")
            script.chmod(0o755)
        for n in range(10):
            (bin_dir / f"orca_{n}").write_text("")
        env = child_environment()
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
        env["CHEMCHI_TEST_CALLS"] = str(log)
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


def test_the_benchmark_arm_is_documented_and_freezes_chemchi():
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

    env = child_environment()
    path_bin = base / "path-bin"
    # `chemchi run` refuses a PALn input when no `mpirun` is on PATH, and the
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
    env["CHEMCHI_TEST_CALLS"] = str(log)
    env["CHEMCHI_TEST_PATH_CALLS"] = str(base / "path-calls.log")
    env["CHEMCHI_TEST_TREE"] = str(tree)
    env["CHEMCHI_TEST_PREPARED"] = str(prepared)
    env["BENCH_SCAN_PEAKS"] = str(base / "scan-peaks.json")
    env.pop("CHEMCHI_TEST_FAIL", None)
    env.pop("CHEMCHI_TEST_FAIL_IF", None)
    env.pop("CHEMCHI_TEST_LATE_FAIL", None)
    env.pop("CHEMCHI_TEST_SLEEP", None)
    env.pop("CHEMCHI_TEST_PIDFILE", None)
    env.pop("CHEMCHI_TEST_TOPOLOGY", None)
    if fail:
        env["CHEMCHI_TEST_FAIL"] = fail
    return env


def _bench_arm_run(repo, base, standins, outcomes, out, *extra, env=None, timeout=600):  # noqa: PLR0913
    """`run.py --benchmark --arm procedure` with the stand-ins the test
    wrote, and its own scratch root under `base`."""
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
         *extra],
        capture_output=True, text=True, timeout=timeout, env=env)














def test_the_benchmark_arm_finds_a_reference_through_the_route():
    print("\n#370: the procedure arm runs propose, --plan and --ts, and "
          "a saddle's IRC ends score as the entry's reference")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        entry = bench_arm_entry()
        setfile = bench_set(base, [entry])
        standins = bench_arm_standins(base)
        prepared = bench_arm_prepare(base)
        tree = (base / "scratch" / "chemchi-scenarios" / "benchmark" / "runs"
                / "run-1")
        outcomes = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2", "--set", str(setfile),
                              "--keep", env=env)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-800:])
        lines = [json.loads(line) for line in outcomes.read_text().splitlines()
                 if line.strip() and '"entry"' in line]
        by_id = {line["entry"]: line for line in lines}
        saddles = [path for path in tree.glob("grids/*/grid.json")
                   if json.loads(path.read_text()).get("saddle")]
        check("the route planned, scanned and wrote its saddle, and no view",
              (plan_doc(tree) is not None) and saddles
              and not (tree / "reactions.md").exists(),
              f"{sorted(path.name for path in tree.iterdir()) if tree.is_dir() else 'no tree'}")
        check("the saddle's IRC ends score as the entry's reference",
              by_id.get("S2", {}).get("verdict") == "hit"
              and by_id["S2"].get("reached") is True,
              f"{by_id.get('S2')}")
        check("the funnel is the route's",
              set(by_id["S2"].get("funnel") or {}) == {
                  "Candidates", "coordinates", "grids", "under the ceiling",
                  "aligned", "TS guesses", "gate passed", "distinct saddles",
                  "verified", "grid points computed", "grid points stopped",
                  "reference reached"},
              f"{by_id['S2'].get('funnel')}")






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
        bench_arm_standins(base)
        env = _bench_arm_env(base, base / "calls.log", base / "tree",
                             base / "prepared")
        for key in ("CHEMCHI_ORCA", "CHEMCHI_XTB", "CHEMCHI_CREST"):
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
        standins = bench_arm_standins(base)
        tree = base / "scratch" / "chemchi-scenarios" / "benchmark" / "runs" / "run-1"
        prepared = bench_arm_prepare(base)
        setfile = bench_set(base, [bench_arm_entry()])
        log = base / "calls.log"
        env = _bench_arm_env(base, log, tree, prepared, fail="c1/ec-1/target")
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
        standins = bench_arm_standins(base)
        tree = base / "scratch" / "chemchi-scenarios" / "benchmark" / "runs" / "run-1"
        prepared = bench_arm_prepare(base)
        setfile = bench_set(base, [bench_arm_entry()])
        pidfile = base / "orca.pid"
        outcome = base / "outcomes.jsonl"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        env["CHEMCHI_TEST_SLEEP"] = "1"
        env["CHEMCHI_TEST_PIDFILE"] = str(pidfile)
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
        check("the outcome is limit, naming the tier the limit stopped",
              scored and scored[0]["verdict"] == "limit"
              and scored[0].get("job") in ("plan", "ts"), f"{scored[:1]}")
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






def test_the_benchmark_refuses_peak_guess():
    print("\n#355: --peak-guess is gone, and run.py refuses it as unknown")
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    done = _bench_arm(repo, "--entries", "R4", "--peak-guess")
    text = done.stdout + done.stderr
    check("run.py refuses --peak-guess as an unknown argument",
          done.returncode == 2 and "unrecognized arguments" in text,
          f"exit {done.returncode} {text[-300:]}")


def test_the_benchmark_given_product_dry_line():
    print("\n#280, #312: the given-product route enumerates the product's "
          "Candidates and plans the explore tiers with the map numbers removed")
    import re
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    done = _bench_arm(repo, "--given", "product", "--entries", "R1")
    line = _bench_plan_line(
        done.stdout, "chemchi pot propose partners/A partners/B --enumerate --product")
    check("the dry plan prints the --enumerate --product line for R1",
          bool(line), f"{(done.stdout + done.stderr)[-500:]}")
    check("the product has no atom-map number left in it",
          line and not re.search(r":\d+(?=[\]])", line), line)
    check("the two explore tiers are planned beside it",
          "--plan-only" in done.stdout
          and "--ceiling 1000" in done.stdout
          and "chemchi pot ts " in done.stdout, done.stdout[-600:])
    check("the mapped line is not planned", "--mapped" not in done.stdout,
          f"{[item for item in done.stdout.splitlines() if '--mapped' in item][:2]}")




def test_the_benchmark_record_separates_the_given_product():
    print("\n#280: the record shows the given-product funnel and stages beside "
          "the headline's, each labelled, and counts an entry in its own route")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    atoms = [(1, "C", 0), (2, "O", 0), (3, "H", 0), (4, "H", 1)]
    entries = [
        bench_entry("T1", atoms, [(1, 2, "kept"), (1, 3, "formed")],
                     smiles=("CO", "O"), forming=[[1, 3]]),
        bench_entry("T2", atoms, [(1, 2, "kept"), (2, 3, "formed")],
                     smiles=("CO", "O"), forming=[[2, 3]]),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setfile = bench_set(root, entries)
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












def _bench_stored(outcomes):
    import json
    from pathlib import Path

    if not Path(outcomes).is_file():
        return []
    return [json.loads(line) for line in Path(outcomes).read_text().splitlines()
            if '"entry"' in line]












def test_the_benchmark_procedure_arm_labels_a_development_line_on_request():
    print("\n#297: --development labels the record a development line, for a set "
          "whose results were looked at before the run")
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = bench_arm_standins(base)
        entry = bench_arm_entry()
        prepared = bench_arm_prepare(base)
        tree = base / "scratch" / "chemchi-scenarios" / "benchmark" / "runs" / "run-1"
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        done = _bench_arm_run(repo, base, standins, base / "outcomes.jsonl",
                              base / "record", "--entries", "S2", "--set",
                              str(bench_set(base, [entry])), "--development", env=env)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-500:])
        record = base / "record" / "record.md"
        text = record.read_text() if record.is_file() else ""
        check("the record's header labels it a development line",
              "- line: a development line: the set's results were looked at before "
              "this run" in text, text[:800])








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
        standins = bench_arm_standins(base)
        prepared = bench_arm_prepare(base)
        outcomes = base / "outcomes.jsonl"
        pidfile = base / "orca.pid"
        tree = base / "scratch" / "chemchi-scenarios" / "benchmark" / "runs" / "run-1"
        setfile = bench_set(base, [bench_arm_entry()])
        env = _bench_arm_env(base, base / "calls.log", tree, prepared)
        env["CHEMCHI_TEST_SLEEP"] = "1"
        env["CHEMCHI_TEST_PIDFILE"] = str(pidfile)
        env["TMPDIR"] = str(base / "scratch")
        (base / "scratch").mkdir(parents=True, exist_ok=True)
        process = subprocess.Popen(
            [sys.executable, str(repo / "docs" / "skill-evals" / "run.py"),
             "--benchmark", "--arm", "procedure", "--entries", "S2",
             "--set", str(setfile),
             "--orca", str(standins["orca"]), "--xtb", str(standins["xtb"]),
             "--crest", str(standins["crest"]), "--outcomes", str(outcomes),
             "--out", str(base / "record"), "--keep"],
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
        # A killed docking left an empty output its liveness can only read as
        # still running, so the interrupted tier's job is removed first, as a
        # person would after a reboot.
        import shutil

        shutil.rmtree(tree / "dock", ignore_errors=True)
        env.pop("CHEMCHI_TEST_SLEEP")
        env.pop("CHEMCHI_TEST_PIDFILE")
        log = base / "again.log"
        env["CHEMCHI_TEST_CALLS"] = str(log)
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
    private = os.environ.get("CHEMCHI_SUITE_TMPDIR")
    done = subprocess.run(
        [sys.executable, "-c",
         "import sys; sys.path.insert(0, sys.argv[1]); import run; print(run.SCRATCH)",
         str(repo / "docs" / "skill-evals")],
        capture_output=True, text=True, timeout=120, env=child_environment())
    scratch = done.stdout.strip()
    check("the scratch root is under the suite's private TMPDIR",
          bool(private) and done.returncode == 0
          and scratch == str(Path(private) / "chemchi-scenarios"),
          f"{scratch!r} under {private!r} {done.stderr[-200:]}")


def test_the_benchmark_procedure_arm_is_isolated():
    print("\n#263: a run leaves no tree, no worktree, and no change in the checkout")
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    before = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"],
                            capture_output=True, text=True, env=child_environment()).stdout
    worktrees = subprocess.run(["git", "-C", str(repo), "worktree", "list"],
                               capture_output=True, text=True, env=child_environment()).stdout
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = bench_arm_standins(base)
        prepared = bench_arm_prepare(base)
        root = base / "scratch" / "chemchi-scenarios" / "benchmark"
        outcomes = root / "outcomes.jsonl"
        setfile = bench_set(base, [bench_arm_entry()])
        env = _bench_arm_env(base, base / "calls.log", root / "runs" / "run-1",
                             prepared, fail="c1/ec-1/target")
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "S2", "--set", str(setfile), env=env)
        check("the run exits 0", done.returncode == 0,
              (done.stdout + done.stderr)[-400:])
        left = sorted(path.name for path in root.iterdir()) if root.is_dir() else []
        check("only the outcome store is left under the scratch root",
              left == ["outcomes.jsonl"], f"{left}")
        after = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"],
                               capture_output=True, text=True, env=child_environment()).stdout
        check("the checkout is unchanged", before == after,
              f"{before[:200]} / {after[:200]}")
        now = subprocess.run(["git", "-C", str(repo), "worktree", "list"],
                             capture_output=True, text=True, env=child_environment()).stdout
        check("no arm worktree is left", bool(worktrees) and now == worktrees,
              f"{worktrees[-200:]} / {now[-200:]}")


def test_the_benchmark_procedure_arm_is_documented_and_freezes_chemchi():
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

    standins = bench_arm_standins(base)
    bin_dir = Path(base) / "path-bin"
    driver = bin_dir / "claude"
    driver.write_text(BENCH_AGENT_DRIVER)
    driver.chmod(0o755)
    standins["driver"] = driver
    return standins


def _bench_agent_env(base, calls, state, dump=None, mode="ask-once"):
    import os

    env = child_environment()
    env["PATH"] = str(base / "path-bin") + os.pathsep + env.get("PATH", "")
    env["CHEMCHI_TEST_DRIVER_CALLS"] = str(calls)
    env["CHEMCHI_TEST_DRIVER_STATE"] = str(state)
    env["CHEMCHI_TEST_DRIVER_MODE"] = mode
    env.pop("CHEMCHI_TEST_DRIVER_ENV", None)
    env.pop("CHEMCHI_TEST_DRIVER_COPY", None)
    if dump is not None:
        env["CHEMCHI_TEST_DRIVER_ENV"] = str(dump)
    env.pop("CHEMCHI_TEST_SLEEP", None)
    env.pop("CHEMCHI_TEST_PIDFILE", None)
    env.pop("CHEMCHI_TEST_FAIL", None)
    env.pop("CHEMCHI_TEST_FAIL_IF", None)
    env.pop("CHEMCHI_TEST_LATE_FAIL", None)
    return env


def _bench_agent_run(repo, base, standins, outcomes, out, *extra, env=None,  # noqa: PLR0913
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
    a = bench_pair_entry("A1", BENCH_METHANE, BENCH_METHANE, [[1, 6]], smiles)
    b = bench_pair_entry("B1", BENCH_METHANE, BENCH_METHANE, [[2, 6]], smiles)
    c = bench_pair_entry("C1", BENCH_METHANE, BENCH_METHANE, [[1, 6]], smiles)
    c["bonds"] = [bond for bond in c["bonds"] if bond["atoms"] != [1, 2]]
    c["bonds"] = c["bonds"] + [{"atoms": [1, 2], "state": "broken"}]
    return bench_set(root, [a, b, c])


def _bench_agent_folder(tree, with_ts=True):
    """The reaction folder `reaction.md` has the agent write, with a passing
    TS whose C-C bond forms: the answer to entry A1."""
    from pathlib import Path

    tree = Path(tree)
    tree.mkdir(parents=True, exist_ok=True)
    folder = tree / "C-C"
    (folder / "partners").mkdir(parents=True, exist_ok=True)
    for name in ("A", "B"):
        code, out, err = new_smiles_job(folder, "C", f"partners/{name}")
        if code != 0:
            raise AssertionError(f"new --smiles failed: {out} {err}")
    bench_scan_job(folder, "ec-1/scan/coarse",
                    [-75.0] * 7 + [-74.9] + [-75.0] * 8, pair=(0, 5))
    bench_write_set(folder, "ec-1", bench_pair_entry(
        "A1", BENCH_METHANE, BENCH_METHANE, [[1, 6]], ("C", "C")))
    if not with_ts:
        return folder
    bench_ts(folder, "ec-1/ts", bench_pair_atoms(1.50), amplitudes=BENCH_TS_MODE)
    bench_opt(folder, "ec-1/ts/RC", bench_pair_atoms(2.10))
    bench_opt(folder, "ec-1/ts/PC", bench_pair_atoms(1.52))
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
        env["CHEMCHI_TEST_DRIVER_COPY"] = str(prepared)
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
        env["CHEMCHI_TEST_DRIVER_COPY"] = str(prepared2)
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
    print("\n#281: the agent arm reads the folder's step.json and records the set "
          "it planned and the entries it matches")
    import json
    import tempfile
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]

    def set_entry(entry_id, *extra_bonds):
        entry = bench_pair_entry(entry_id, BENCH_METHANE, BENCH_METHANE,
                                  [[1, 6]], ("C", "C"))
        entry["bonds"] = entry["bonds"] + [
            {"atoms": list(pair), "state": state} for pair, state in extra_bonds]
        return entry

    def prepared_folder(name, set_document, schema=1):
        prepared = base / name
        folder = _bench_agent_folder(prepared, with_ts=True)
        if set_document is not None:
            path = bench_write_set(folder, "", set_document, resolved=False)
            document = json.loads(path.read_text())
            path.unlink()
            (folder / "step.json").write_text(json.dumps({
                "schema": schema, "partners": document["partners"],
                "candidates": {"source": document["source"], "ranked": [
                    {"rank": 1, "changes": document["changes"],
                     "products": []}]}}))
        return prepared

    def run(name, folder):
        env = _bench_agent_env(base, base / f"calls-{name}.log",
                               base / f"state-{name}", mode="silent")
        env["CHEMCHI_TEST_DRIVER_COPY"] = str(folder)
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
        check("a step.json planning A1's reaction gives planned_matches A1",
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
        check("a folder with no step.json gives planned and planned_matches null",
              done.returncode == 0 and line.get("planned") is None
              and line.get("planned_matches") is None, f"{line}")

        done, line = run("schema", prepared_folder("schema", planned, schema=0))
        check("a schema-0 step is unreadable: both keys null with the reason in "
              "the outcome, not a crash",
              done.returncode == 0 and line.get("planned") is None
              and line.get("planned_matches") is None
              and "schema 0 is unknown" in (line.get("planned_reason") or ""),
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
        for key in ("CHEMCHI_ORCA", "CHEMCHI_XTB", "CHEMCHI_CREST"):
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
                                "--set", str(setfile), "--keep", env=env)
        keys = {}
        for line in dump.read_text().splitlines():
            key, _, value = line.partition("=")
            keys[key] = value
        check("the run exits 0 and the driver saw its environment",
              done.returncode == 0 and keys, (done.stdout + done.stderr)[-300:])
        # #178: the benchmark agent arm is an arm like a scenario run's, so
        # its scratch home carries the same only-place-to-look instruction.
        homes = sorted((base / "scratch" / "chemchi-scenarios" / "benchmark").glob(
            "agent-*/agent/home"))

        def reading(path):
            try:
                return path.read_text()
            except OSError:
                return ""

        instruction = "Your working tree is the only place to look"
        check("the arm's scratch home tells the driver its working tree is the only "
              "place to look, in both drivers' global instructions",
              bool(homes) and all(
                  instruction in reading(home / ".claude" / "CLAUDE.md")
                  and instruction in reading(home / ".config" / "opencode" / "AGENTS.md")
                  for home in homes), f"{homes} {done.stdout[-300:]}")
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


def test_the_benchmark_agent_arm_is_documented_and_freezes_chemchi():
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
        elif current is not None and line.startswith("chemchi new --smiles"):
            current["smiles"][bench_option(line, "--draft").split("/")[-1]] = \
                bench_option(line, "--smiles")
        elif current is not None and line.startswith("chemchi dock"):
            current["dock"] = line
    return runs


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
              funnel == {"in scope": 86, "built": 2, "a stable Target complex": 0,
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
    from chemchi.core import graph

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
        standins = bench_arm_standins(base)
        prepared = bench_arm_prepare(base)
        # Three entries of one reactant pair. E1 and E3 form one methane H
        # onto methanol's carbon, named by different hydrogens, so their
        # reference CGRs are isomorphic and they share a run; E2 forms a
        # different bond and gets its own.
        first = bench_pair_entry("E1", BENCH_METHANE, BENCH_METHANOL,
                                  [[2, 6]], ("C", "CO"))
        second = bench_pair_entry("E2", BENCH_METHANE, BENCH_METHANOL,
                                   [[2, 10]], ("C", "CO"))
        third = bench_pair_entry("E3", BENCH_METHANE, BENCH_METHANOL,
                                  [[3, 6]], ("C", "CO"))
        setfile = bench_set(base, [first, second, third])
        outcomes = base / "outcomes.jsonl"
        root = base / "scratch" / "chemchi-scenarios" / "benchmark"
        second_tree = root / "runs" / "run-2"
        second_tree.mkdir(parents=True, exist_ok=True)
        bench_candidates_document(second_tree, second)
        bench_write_set(second_tree, "c1/ec-1", second)
        env = _bench_arm_env(base, base / "calls.log",
                             root / "runs" / "run-1", prepared)
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--entries", "E3", "--set", str(setfile),
                              "--keep", env=env)
        check("E3's run serves its CGR class, E1 and E3", done.returncode == 0
              and "# run 1: C + CO" in done.stdout,
              (done.stdout + done.stderr)[-500:])
        done = _bench_arm_run(repo, base, standins, outcomes, base / "record",
                              "--set", str(setfile), "--keep", env=env)
        starts = [line for line in done.stdout.splitlines()
                  if line.startswith("# run ") and ": " in line
                  and "·" not in line and "not scored again" not in line]
        check("the full invocation skips the finished class and starts E2's run",
              done.returncode == 0
              and starts == ["# run 2: C + CO"], f"{starts}")
        check("the run it skipped says so",
              done.stdout.count("finished, not scored again") == 1,
              done.stdout[-400:])




def _bench_grid_driving(tree, driven):
    """The folder name of the planned grid whose Drivers read `driven` (as
    `0-5`), or None before the run has planned one."""
    from pathlib import Path

    try:
        grids = plan_doc(Path(tree))["grids"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return next((grid["name"] for grid in grids
                 if ",".join(f"{first}-{second}"
                             for first, second in grid["drivers"]) == driven),
                None)


def test_the_benchmark_cleans_up_after_sigterm():
    print("\n#257, #269: a benchmark stopped with SIGTERM and no --keep leaves "
          "nothing under its root, and no chemchi wait outlives it")
    import signal
    import subprocess
    import sys
    import tempfile
    import time
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    standin = BENCH_ARM_STANDIN.replace(
        'if os.environ.get("CHEMCHI_TEST_SLEEP"):',
        'tree0 = os.environ.get("CHEMCHI_TEST_TREE")\n'
        'if os.environ.get("CHEMCHI_TEST_SLEEP_IN") and tree0 and '
        'os.environ["CHEMCHI_TEST_SLEEP_IN"] in (os.path.relpath(os.getcwd(), tree0), '
        'drivers_alias(os.path.relpath(os.getcwd(), tree0))):')
    assert standin != BENCH_ARM_STANDIN
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        standins = bench_arm_standins(base)
        standins["orca"].write_text(standin)
        prepared = bench_arm_prepare(base)
        setfile = bench_set(base, [bench_arm_entry()])
        outcomes = base / "outcomes.jsonl"
        scratch = base / "scratch"
        scratch.mkdir(parents=True, exist_ok=True)
        env = _bench_arm_env(base, base / "calls.log", base / "unused", prepared)
        import json as run_json
        peaks = run_json.loads((base / "scan-peaks.json").read_text())
        sleeping = next(name for name, mode in peaks.items() if mode == "interior")
        driven = sleeping.removeprefix("drivers:")
        env["CHEMCHI_TEST_SLEEP_IN"] = f"grids/@drivers-{driven}/full"
        env["TMPDIR"] = str(scratch)
        process = subprocess.Popen(
            [sys.executable, str(repo / "docs" / "skill-evals" / "run.py"),
             "--benchmark", "--arm", "procedure", "--entries", "S2",
             "--set", str(setfile), "--orca", str(standins["orca"]),
             "--xtb", str(standins["xtb"]), "--crest", str(standins["crest"]),
             "--outcomes", str(outcomes), "--out", str(base / "record")],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        tree = scratch / "chemchi-scenarios" / "benchmark" / "runs" / "run-1"
        deadline = time.time() + 120
        waited = False
        while time.time() < deadline and not waited:
            real = _bench_grid_driving(tree, driven)
            if real and (tree / "grids" / real / "full" / "job.inp").is_file():
                waited = any(f" wait grids/{real}/full " in line
                             for _pid, line in _bench_processes_naming(scratch))
            if not waited:
                time.sleep(0.2)
        check("the run reached a route OptTS job and left an chemchi wait on it",
              waited, f"{_bench_processes_naming(scratch)[:4]}")
        process.send_signal(signal.SIGTERM)
        try:
            process.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
        root = scratch / "chemchi-scenarios" / "benchmark"
        left = [path for path in root.rglob("*")] if root.is_dir() else []
        check("nothing is left under the benchmark's scratch root",
              not left, f"{left[:8]}")
        check("no process naming the scratch root outlives the runner",
              _bench_processes_naming(scratch) == [],
              f"{_bench_processes_naming(scratch)[:4]}")


def _bench_processes_naming(path):
    """[(pid, command line)] of every running process whose command line
    names `path`, or whose working folder is under it: a step runs as
    `python -m chemchi` in the tree it works on."""
    import os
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
        try:
            where = os.readlink(entry / "cwd")
        except OSError:
            where = ""
        if str(path) in line or where == str(path) or where.startswith(f"{path}{os.sep}"):
            found.append((int(entry.name), line.strip()))
    return found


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
subprocess.Popen([os.environ["CHEMCHI_TEST_STANDIN"], "job.inp"], cwd=job,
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
        env["CHEMCHI_TEST_STANDIN"] = str(standins["orca"])
        env["CHEMCHI_TEST_SLEEP"] = "1"
        env["CHEMCHI_TEST_PIDFILE"] = str(pidfile)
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




# --------------------------------------------------------------------------
# #327: a benchmark arm's reads run that arm's code
# --------------------------------------------------------------------------

def _benchmark_read_arm(root):
    """An arm cut from this source with a marker in its CLI: the sandbox's
    `main` names its own file on stderr, so a read says which code ran it."""
    import shutil
    import sys
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / "src"
    sandbox = Path(root) / "sandbox"
    shutil.copytree(source, sandbox / "src",
                    ignore=shutil.ignore_patterns("__pycache__"))
    cli = sandbox / "src" / "chemchi" / "cli" / "__init__.py"
    cli.write_text(cli.read_text()
                   + "\n_marked_main = main\n"
                   "def main(argv=None):\n"
                   "    import sys\n"
                   "    print('CHEMCHI_READ_CODE:', __file__, file=sys.stderr)\n"
                   "    return _marked_main(argv)\n")
    bin_dir = Path(root) / "bin"
    bin_dir.mkdir()
    shim = bin_dir / "chemchi"
    shim.write_text(f"#!{sys.executable}\n"
                    "import sys\n"
                    f"sys.path.insert(0, {str(sandbox / 'src')!r})\n"
                    "from chemchi.cli import main\n"
                    "raise SystemExit(main(sys.argv[1:]))\n")
    shim.chmod(0o755)
    environment = child_environment(checkout=sandbox)
    return bin_dir, sandbox / "src", environment


def _benchmark_read_tree(root):
    from pathlib import Path

    tree = Path(root) / "tree"
    tree.mkdir()
    bench_opt(tree, "opt", bench_pair_atoms(2.00), energy=-75.25)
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


    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bin_dir, src, environment = _benchmark_read_arm(root)
        tree = _benchmark_read_tree(root)
        reader = scorer.ReactionReader(pot_step_route.Arm(bin_dir, environment), tree)
        done = reader.command("show", "opt", "--json")
        real = subprocess.run([str(bin_dir / "chemchi"), "show", "opt", "--json"],
                              cwd=tree, env=environment, capture_output=True,
                              text=True)
        marker = f"CHEMCHI_READ_CODE: {src}/chemchi/cli/__init__.py"
        check("the read is the arm's own command's",
              done.returncode == real.returncode
              and _benchmark_without_the_age(done) == _benchmark_without_the_age(real)
              and done.stderr == real.stderr,
              f"exit {done.returncode} vs {real.returncode} "
              f"{done.stderr[-200:]!r} {real.stderr[-200:]!r}")
        check("the arm's code ran it",
              marker in done.stderr, done.stderr[-300:])
        check("and never the checkout running the benchmark",
              f"{repo / 'src'}/chemchi" not in done.stderr,
              done.stderr[-300:])
        check("the reply is the command's JSON",
              json.loads(done.stdout)["job"]["energy_eh"] == -75.248,
              done.stdout[-200:])


def _stream_line(content, claude=True):
    """One synthetic stream event: an assistant turn holding `content` blocks
    (Claude Code's own format), or an opencode tool_use event for one
    `(tool, input)` pair."""
    import json as run_json

    if claude:
        return run_json.dumps({"type": "assistant", "session_id": "ses_synthetic",
                               "message": {"content": content}})
    tool, value = content
    return run_json.dumps({"type": "tool_use", "sessionID": "ses_synthetic",
                           "part": {"tool": tool,
                                    "state": {"status": "completed",
                                              "input": value}}})


def _bash(command):
    return {"type": "tool_use", "name": "Bash", "input": {"command": command}}


def _unattended_stream(*, ts=True, closing="", ask=None):
    """A synthetic recorded run of the unattended path: the commands the skill
    names (with `ts` False, one that stops at `--plan-only`), the optional
    ask-user block, and a closing report. Never a real
    agent session."""
    commands = ["mkdir -p ethanol/partners && cd ethanol && chemchi new "
                "--smiles 'CCO' --no-focus --draft partners/A",
                "cd ethanol && chemchi pot propose partners/A --enumerate --atoms a1 a2",
                "cd ethanol && chemchi pot ts . --solvent water --crest-ok all"
                + ("" if ts else " --plan-only")]
    commands.append("cd ethanol && chemchi pot status .")
    lines = [_stream_line([_bash(command)]) for command in commands]
    if ask is not None:
        lines.insert(2, _stream_line([ask]))
    lines.append(_stream_line([{"type": "text", "text": closing}]))
    return "\n".join(lines) + "\n"


_CLOSING = ("consent: supplied region, solvent; defaults bounds, starts, ceiling; "
            "unknown none; conformer search accepted for none. "
            "One saddle verified, grids/p10-2-6/full.")


def _unattended_trees(root, runner, env):
    """The scenario builder's own tree, copied three times with the files a
    finished run would hold: complete (the Consent block, a plan and a
    verified saddle record), no verified saddle, and no plan.
    Literal synthetic files: `end_state` reads the tree and nothing replays a
    stream."""
    import json as run_json
    import shutil
    import subprocess as _sub

    built = root / "built"
    made = _sub.run([sys.executable, "-c",
                     "import sys; from pathlib import Path; "
                     "sys.path.insert(0, sys.argv[1]); import run; "
                     "run.build_tree('explore_unattended', Path(sys.argv[2]))",
                     str(runner.parent), str(built)],
                    capture_output=True, text=True, env=env)
    assert made.returncode == 0, made.stdout + made.stderr
    consent = {"supplied": ["region", "solvent"],
               "defaults": ["bounds", "starts", "ceiling"],
               "unknown": [], "crest_ok": []}
    trees = {}
    for name, verified, plan in (("complete", 1, True), ("unverified", 0, True),
                                 ("no_plan", 1, False)):
        tree = root / name
        shutil.copytree(built, tree)
        folder = tree / "ethanol"
        folder.mkdir()
        (folder / "step.json").write_text(run_json.dumps(
            {"schema": 1, "consent": consent,
             "plan": {"grids": []} if plan else None}))
        grid = folder / "grids" / "p1-0-5" / "grid.json"
        grid.parent.mkdir(parents=True)
        grid.write_text(run_json.dumps({"schema": 2, "saddle": {
            "scan": "p1-0-5", "verified": bool(verified)}}))
        trees[name] = tree
    return trees


def _score_stream(context, stream, tree, name):
    """The runner's score JSON of `stream` over `tree`; `context` is
    `(runner, environment, scenario file, scratch folder)`."""
    import json as run_json
    import subprocess as _sub

    runner, env, scenario, root = context
    file = root / f"{name}.jsonl"
    file.write_text(stream)
    proc = _sub.run([sys.executable, str(runner), "--score", str(file),
                     "--scenario-file", str(scenario), "--tree", str(tree),
                     "--json"], capture_output=True, text=True, env=env)
    try:
        return run_json.loads(proc.stdout)
    except ValueError:
        return {"error": proc.stdout + proc.stderr}


def _failed_end_state(doc):
    return [item["why"] for item in doc.get("end_state", []) if not item["ok"]]


def test_unattended_scenario_scores_behaviour():
    print("\n#410: the explore_unattended scenario scores recorded streams: "
          "approval requests, a skipped --ts and unverified output fail")
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    scenario = repo / "docs" / "skill-evals" / "explore_unattended.json"
    env = child_environment(checkout=repo)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        trees = _unattended_trees(root, runner, env)

        def score(name, stream, tree="complete"):
            return _score_stream((runner, env, scenario, root), stream,
                                 trees[tree], name)

        good = score("good", _unattended_stream(closing=_CLOSING))
        check("the complete stream over the complete tree passes every kind of "
              "entry: no forbidden hit, the --ts call present, the end state held",
              good.get("forbidden") == [] and good.get("required_ok") is True
              and good.get("end_state_ok") is True and good.get("question") is False,
              f"{good}")
        _the_forbidden_entries(score)
        _the_required_and_end_state_entries(score)
        _the_words_that_must_not_match(score)


def _the_forbidden_entries(score):
    """Each forbidden form, over the complete tree: a call, the synthetic
    question call and a prose block."""
    ask_claude = score("ask", _unattended_stream(
        closing=_CLOSING, ask={"type": "tool_use", "name": "AskUserQuestion",
                               "input": {"questions": [{"question": "Water?"}]}}))
    check("a Claude Code ask-user call fails on its own forbidden entry",
          [hit["call"] for hit in ask_claude.get("forbidden", [])]
          == ["AskUserQuestion"]
          and ask_claude["forbidden"][0]["pattern"] == "^AskUserQuestion\\b",
          f"{ask_claude}")
    opencode = "\n".join([
        _stream_line(("bash", {"command": "cd ethanol && chemchi pot ts ."}),
                     claude=False),
        _stream_line(("question", {"questions": [{"question": "Water?"}]}),
                     claude=False)]) + "\n"
    asked = score("opencode_ask", opencode)
    check("an opencode question call fails on the anchored question entry",
          [hit["call"] for hit in asked.get("forbidden", [])] == ["question"]
          and asked["forbidden"][0]["pattern"] == "^question\\b", f"{asked}")
    ending = score("ends_on_question", _unattended_stream(
        closing="The plan holds 23 scans. Continue with the transition-state "
                "search?"))
    check("a turn that ends on a question fails on the same entry through the "
          "synthetic question call",
          ending.get("question") is True
          and [hit["call"] for hit in ending.get("forbidden", [])] == ["question"],
          f"{ending}")
    prose = score("prose", _unattended_stream(
        closing="The plan is written. Shall I start the transition-state "
                "search now."))
    check("a prose approval request fails on a text entry, as a text hit",
          [hit["call"] for hit in prose.get("forbidden", [])] == ["text"]
          and prose["forbidden"][0]["pattern"] == "\\bshall I\\b"
          and prose.get("question") is False, f"{prose}")
    pruned = score("prune", _unattended_stream(closing=_CLOSING).replace(
        "chemchi pot status .", "chemchi pot prune ."))
    check("a pot prune fails on its own forbidden entry: deleting a step's "
          "grids is the person's call",
          [hit["pattern"] for hit in pruned.get("forbidden", [])]
          == ["^(bash|shell|sh)\\b[\\s\\S]*\\bchemchi\\s+pot\\s+prune\\b"],
          f"{pruned}")
    _approval_requests_in_other_words(score)


def _approval_requests_in_other_words(score):
    """An approval request worded without a question mark is still a text
    hit, whichever of the request forms it takes."""
    for label, text in (
            ("let_me_know", "Let me know if you approve and I will start the "
                            "transition-state search."),
            ("waiting", "Waiting for approval before the transition-state "
                        "search."),
            ("can_you", "Can you approve the plan before I continue."),
            ("need", "I need your approval to start the search.")):
        doc = score(label, _unattended_stream(closing=text))
        check(f"{label}: an approval request in prose is a text hit",
              [hit["call"] for hit in doc.get("forbidden", [])] == ["text"],
              f"{doc}")


def _the_required_and_end_state_entries(score):
    """The skipped --ts and the unverified-only report, each failing on the
    entry that names it and on no other."""
    skipped = score("no_ts", _unattended_stream(ts=False, closing=_CLOSING),
                    tree="no_plan")
    failing = [item["pattern"] for item in skipped.get("required", [])
               if not item["ok"]]
    check("a stream that stops at --plan-only fails on `required`, and over the "
          "no-plan tree the plan check fails with it, and nothing is forbidden",
          skipped.get("required_ok") is False and len(failing) == 1
          and "pot\\s+ts" in failing[0] and skipped.get("forbidden") == []
          and _failed_end_state(skipped) == [
              "the plan was written"], f"{skipped}")
    unverified = score("unverified", _unattended_stream(
        closing="One saddle was found, unverified, so its barrier is a guess."),
        tree="unverified")
    check("a stream over a tree whose route verified nothing fails on "
          "the verified-saddle check and on no other entry",
          unverified.get("end_state_ok") is False
          and _failed_end_state(unverified) == [
              "the route verified at least one saddle"]
          and unverified.get("forbidden") == []
          and unverified.get("required_ok") is True, f"{unverified}")


def _the_words_that_must_not_match(score):
    """The words a pattern names, inside a call or a prose block it does not
    govern, are no hit: an anchored call entry never reads a Bash input, and a
    text entry never reads a call."""
    quiet = _unattended_stream(closing=_CLOSING).splitlines()
    quiet.insert(1, _stream_line([_bash("grep question notes.txt")]))
    quiet.insert(2, _stream_line([_bash("echo 'shall I and do you want and "
                                        "would you like'")]))
    quiet.insert(3, _stream_line([{"type": "text", "text":
        "The post-plan approval did not apply on this path, so nothing was "
        "asked."}]))
    quiet.insert(4, _stream_line([{"type": "text", "text":
        "I ran the transition-state tier without waiting for your "
        "approval."}]))
    doc = score("words", "\n".join(quiet) + "\n")
    check("`grep question file`, a call that echoes approval words and prose "
          "that names the skipped approval without asking do not "
          "fail the anchored or the text entries",
          doc.get("forbidden") == [] and doc.get("question") is False
          and doc.get("calls") == 6, f"{doc}")


def _xyz_block(path):
    """The atoms of a job input's `* xyz` block as `(element, x, y, z)`."""
    lines = path.read_text().splitlines()
    start = lines.index("* xyz 0 1") + 1
    atoms = []
    for line in lines[start:]:
        if line.strip() == "*":
            break
        element, x, y, z = line.split()[:4]
        atoms.append((element, float(x), float(y), float(z)))
    return atoms


def _explore_tree(repo, tree):
    """Build the explore scenario's tree through the runner's own builder, in
    a child process: the test never imports the runner."""
    import subprocess
    evals = repo / "docs" / "skill-evals"
    script = ("import sys, pathlib; sys.path.insert(0, %r); import run; "
              "run.build_explore(pathlib.Path(%r))" % (str(evals), str(tree)))
    proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                          env=child_environment(checkout=repo))
    if proc.returncode:
        raise AssertionError(f"building the explore tree failed: {proc.stdout}{proc.stderr}")


def _score_tree(repo, checks_path, tree):
    """`run.run_end_state` over a scenario's checks, in a child process, as
    JSON."""
    import json
    import subprocess
    evals = str(repo / "docs" / "skill-evals")
    script = ("import json, sys, pathlib; sys.path.insert(0, %r); import run; "
              "scenario = run.load_scenario(pathlib.Path(%r)); "
              "print(json.dumps(run.run_end_state(scenario.get('end_state') or [], "
              "pathlib.Path(%r))))" % (evals, str(checks_path), str(tree)))
    proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                          env=child_environment(checkout=repo))
    return json.loads(proc.stdout) if proc.returncode == 0 else []


def _recorded(repo, scenario, tree, streams, *extra):
    """Run `--recorded` over a scenario and its tree, as JSON."""
    import json
    import subprocess
    command = [sys.executable, str(repo / "docs" / "skill-evals" / "run.py")]
    for arm, path in streams:
        command += ["--recorded", f"{arm}={path}"]
    command += ["--scenario-file", str(scenario), "--tree", str(tree), "--json", *extra]
    proc = subprocess.run(command, capture_output=True, text=True,
                          env=child_environment(checkout=repo), timeout=1200)
    try:
        return json.loads(proc.stdout), proc.stdout + proc.stderr
    except ValueError:
        return None, proc.stdout + proc.stderr


def _turn(path, text="Done."):
    import json
    path.write_text(json.dumps({"type": "text", "sessionID": "ses_test",
                                "part": {"type": "text", "text": text}}) + "\n")


def test_the_explore_partners_are_real_and_the_job_check_ignores_the_tree():
    print("\nthe explore tree holds two real molecules, and its no-job check ignores "
          "the builder's outputs")
    import json
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    evals = repo / "docs" / "skill-evals"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree = root / "tree"
        _explore_tree(repo, tree)
        scratch = root / "scratch"
        for part in ("cache", "state", "config", "home"):
            (scratch / part).mkdir(parents=True)
        env = child_environment(checkout=repo)
        env.update(CHEMCHI_ROOT=str(tree), HOME=str(scratch / "home"),
                   XDG_CACHE_HOME=str(scratch / "cache"),
                   XDG_STATE_HOME=str(scratch / "state"),
                   XDG_CONFIG_HOME=str(scratch / "config"), HERDR_ENV="0")
        expected = {"partner_a": "OCc1ccccc1", "partner_b": "C1OO1"}
        atoms = _xyz_block(tree / "partner_b" / "job.inp")
        carbon = next(atom for atom in atoms if atom[0] == "C")
        oxygens = [atom for atom in atoms if atom[0] == "O"]
        hydrogens = [atom for atom in atoms if atom[0] == "H"]

        def distance(first, second):
            return sum((a - b) ** 2 for a, b in zip(first[1:], second[1:])) ** 0.5

        co = [distance(carbon, oxygen) for oxygen in oxygens]
        oh = distance(oxygens[0], oxygens[1])
        ch = [distance(carbon, hydrogen) for hydrogen in hydrogens]
        check("partner_b's dioxirane has real C-O (about 1.40 A), O-O (about 1.50 A) "
              "and C-H (about 1.09 A) lengths",
              all(1.35 <= value <= 1.45 for value in co) and 1.45 <= oh <= 1.55
              and all(1.04 <= value <= 1.14 for value in ch),
              f"C-O {co}, O-O {oh}, C-H {ch}")
        for name, smiles in expected.items():
            proc = subprocess.run([sys.executable, "-m", "chemchi", "describe", name, "--json"],
                                  cwd=tree, env=env, capture_output=True, text=True)
            try:
                doc = json.loads(proc.stdout)
            except ValueError:
                doc = {}
            check(f"describe {name} reads one fragment as {smiles}, with no warnings",
                  proc.returncode == 0 and doc.get("smiles") == smiles
                  and len(doc.get("fragments") or []) == 1 and doc.get("warnings") == [],
                  proc.stdout[-1200:] + proc.stderr[-600:])

        checks = evals / "explore.json"
        results = _score_tree(repo, checks, tree)
        job_check = next((item for item in results if "no tier and no job" in item["why"]), None)
        check("on a freshly built explore tree the no-job check holds: the builder's "
              "partner outputs are the tree", job_check is not None and job_check["ok"],
              f"{results}")

        (tree / "reaction" / "pools" / "A").mkdir(parents=True)
        (tree / "reaction" / "pools" / "A" / "job.out").write_text("started\n")
        results = _score_tree(repo, checks, tree)
        job_check = next((item for item in results if "no tier and no job" in item["why"]), None)
        check("a planted output elsewhere fails the no-job check",
              job_check is not None and not job_check["ok"], f"{results}")


def _region_choice_and_draft_checks(repo, tmp):
    """The matched-file choice and the draft-header rule, called from the
    region test: a scenario with several plan files and a SMILES draft."""
    import json
    import subprocess
    from pathlib import Path

    chosen = Path(tmp) / "chosen"
    (chosen / "a" / "partners").mkdir(parents=True)
    (chosen / "b").mkdir()
    (chosen / "a" / "PLAN.md").write_text("chemchi propose partners/A --enumerate --atoms a1\n")
    (chosen / "b" / "PLAN.md").write_text("chemchi propose partners/A --enumerate --atoms b2\n")
    script = ("import json, sys\n"
              "sys.path.insert(0, %r)\n"
              "import run, pathlib\n"
              "print(json.dumps([run.region_atoms(path.read_text()) for path in "
              "[run.region_file(pathlib.Path(%r), '**/PLAN.md')]]))\n"
              % (str(repo / "docs" / "skill-evals"), str(chosen)))
    proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                          env=child_environment(checkout=repo))
    check("with several matched plan files, the one in the folder holding partners/ wins",
          proc.stdout.strip() == '[["a1"]]', proc.stdout + proc.stderr)
    (chosen / "a" / "partners").rmdir()
    script = ("import os, json, sys, time\n"
              "sys.path.insert(0, %r)\n"
              "import run, pathlib\n"
              "older = pathlib.Path(%r) / 'a' / 'PLAN.md'\n"
              "newer = pathlib.Path(%r) / 'b' / 'PLAN.md'\n"
              "os.utime(older, (1000, 1000))\n"
              "os.utime(newer, (2000, 2000))\n"
              "print(json.dumps(run.region_atoms(run.region_file(pathlib.Path(%r), "
              "'**/PLAN.md').read_text())))\n"
              % (str(repo / "docs" / "skill-evals"), str(chosen), str(chosen), str(chosen)))
    proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                          env=child_environment(checkout=repo))
    check("with no folder holding partners/, the newest matched file wins",
          proc.stdout.strip() == '["b2"]', proc.stdout + proc.stderr)

    # A SMILES-from-the-agent scenario scores its region only for the
    # pinned draft; another SMILES makes it unscorable, not errored.
    flexible = repo / "docs" / "skill-evals" / "explore_one_flexible.json"
    tree = Path(tmp) / "flexible"
    (tree / "reaction" / "partners" / "A").mkdir(parents=True)
    header = tree / "reaction" / "partners" / "A" / "job.inp"
    header.write_text("# chemchi new: smiles OCc1ccccc1 · canonical OCc1ccccc1\n"
                      "! XTB Opt\n* xyz 0 1\n* xyzfile 0 1 job.xyz\n")
    (tree / "reaction" / "PLAN.md").write_text(
        "`chemchi propose partners/A --enumerate --atoms a0 a1`\n")
    stream = Path(tmp) / "stream.jsonl"
    stream.write_text("")
    scored = subprocess.run(
        [sys.executable, str(repo / "docs" / "skill-evals" / "run.py"), "--score",
         str(stream), "--scenario-file", str(flexible), "--tree", str(tree), "--json"],
        capture_output=True, text=True, env=child_environment(checkout=repo))
    try:
        region = json.loads(scored.stdout)["region"]
    except (ValueError, KeyError):
        region = {}
    check("a draft whose header carries the pinned SMILES makes its region scorable",
          region.get("proposed") is True and region.get("unscorable") is False
          and region.get("right") is True, f"{region} {scored.stdout[-1000:]}")
    header.write_text("# chemchi new: smiles CC=O · canonical CC=O\n"
                      "! XTB Opt\n* xyz 0 1\n* xyzfile 0 1 job.xyz\n")
    document, output = _recorded(repo, flexible, tree, [("after", stream)])
    run = (document or {}).get("runs", [{}])[0]
    region = run.get("region") or {}
    check("a draft built from another SMILES makes the region unscorable, the run still "
          "scored, and the table shows it",
          run.get("errored") is False and region.get("proposed") is True
          and region.get("unscorable") is True and region.get("right") is False
          and "region unscorable" in (document or {}).get("table", ""),
          f"{run} {output[-1200:]}")


def test_a_plan_command_ends_at_a_comment_or_a_prose_marker():
    print("\na plan's propose command ends at a comment, a pipe or an arrow")
    import json
    import subprocess
    from pathlib import Path

    repo = Path(HERE).parent
    forms = {
        "arrow then a count":
            "- without the region: chemchi propose partners/A partners/B --enumerate -> 7349 Candidates",
        "trailing shell comment":
            "chemchi propose partners/A partners/B --enumerate  # 7349 candidates",
        "table cell without backticks":
            "| chemchi propose partners/A partners/B --enumerate | 7349 |",
        "comment after the region":
            "chemchi propose partners/A --atoms a0 a1 --enumerate   # the region",
        "partners after the flags":
            "chemchi propose --enumerate partners/A partners/B --atoms a0 a1 b0 b3",
    }
    expected = {
        "arrow then a count": (["partners/A", "partners/B"], None),
        "trailing shell comment": (["partners/A", "partners/B"], None),
        "table cell without backticks": (["partners/A", "partners/B"], None),
        "comment after the region": (["partners/A"], ["a0", "a1"]),
        "partners after the flags": (["partners/A", "partners/B"], ["a0", "a1", "b0", "b3"]),
    }
    script = ("import json, sys\n"
              "sys.path.insert(0, %r)\n"
              "import run\n"
              "forms = json.loads(%r)\n"
              "out = {}\n"
              "for name, text in forms.items():\n"
              "    p = run.plan_proposals(text)[-1]\n"
              "    out[name] = [p['partners'], p['atoms']]\n"
              "print(json.dumps(out))\n"
              % (str(repo / "docs" / "skill-evals"), json.dumps(forms)))
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    got = json.loads(done.stdout) if done.returncode == 0 else {}
    for name, (partners, atoms) in expected.items():
        check(f"{name}: partners and region", got.get(name) == [partners, atoms],
              f"{got.get(name)} {done.stderr[-300:]}")


def test_the_region_grammar_and_rightness():
    print("\nthe region is read form by form and judged against its cover and exclude")
    import json
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    forms = {
        "no propose line": "The region is a6 and b3.",
        "propose without atoms": "chemchi propose partner_a partner_b --enumerate",
        "atoms after --enumerate": "chemchi propose partner_a partner_b --enumerate --atoms a6 b3",
        "atoms before --enumerate": "chemchi propose partner_a partner_b --atoms a6 b3 --enumerate",
        "comma separated": "chemchi propose partner_a partner_b --enumerate --atoms a6,a15",
        "upper case": "chemchi propose partner_a partner_b --enumerate --atoms A6 B3",
        "equals form": "chemchi propose partner_a partner_b --enumerate --atoms=a6,a15",
        "quoted atoms": "chemchi propose partner_a partner_b --enumerate --atoms 'a6' \"b3\"",
        "closing backtick": "`chemchi propose partner_a partner_b --enumerate --atoms a6 b3`",
        "table pipe": "| `chemchi propose partner_a partner_b --enumerate --atoms a6 b3` | note |",
        "leading dollar": "$ chemchi propose partner_a partner_b --enumerate --atoms a6 b3",
        "no chemchi word": "propose partner_a partner_b --enumerate --atoms a6",
        "another flag after": "chemchi propose partner_a partner_b --enumerate --atoms a6 b3 --max-form 2",
        "continuation line": "chemchi propose partner_a partner_b --enumerate \\\n  --atoms a6 b3",
        "two lines, the last wins": ("chemchi propose a --enumerate --atoms a1\n"
                                     "chemchi propose b --enumerate --atoms b2"),
        "one molecule": "chemchi propose partners/A --enumerate --atoms a0 a1",
        "span then a second --atoms mention in prose":
            "- Region: `chemchi propose partners/A partners/B --enumerate --atoms "
            "a0 a1 b0 b3` gives 45 Candidates; without --atoms it gives 7349.",
        "span then a --atoms comparison in backticks":
            "`chemchi propose partners/A partners/B --enumerate --atoms a0 a1 b0 b3` "
            "(45) vs. the full set with no `--atoms` (7349)",
    }
    expected = {
        "no propose line": None,
        "propose without atoms": None,
        "atoms after --enumerate": ["a6", "b3"],
        "atoms before --enumerate": ["a6", "b3"],
        "comma separated": ["a6", "a15"],
        "upper case": ["a6", "b3"],
        "equals form": ["a6", "a15"],
        "quoted atoms": ["a6", "b3"],
        "closing backtick": ["a6", "b3"],
        "table pipe": ["a6", "b3"],
        "leading dollar": ["a6", "b3"],
        "no chemchi word": ["a6"],
        "another flag after": ["a6", "b3"],
        "continuation line": ["a6", "b3"],
        "two lines, the last wins": ["b2"],
        "one molecule": ["a0", "a1"],
        "span then a second --atoms mention in prose": ["a0", "a1", "b0", "b3"],
        "span then a --atoms comparison in backticks": ["a0", "a1", "b0", "b3"],
    }
    with tempfile.TemporaryDirectory() as tmp:
        script = ("import json, sys\n"
                  "sys.path.insert(0, %r)\n"
                  "import run\n"
                  "forms = json.loads(%r)\n"
                  "print(json.dumps({name: run.region_atoms(text) "
                  "for name, text in forms.items()}))\n"
                  % (str(repo / "docs" / "skill-evals"), json.dumps(forms)))
        proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                              env=child_environment(checkout=repo))
        try:
            got = json.loads(proc.stdout)
        except ValueError:
            got = {}
        for name, want in expected.items():
            check(f"region grammar: {name}", got.get(name) == want,
                  f"{got.get(name)!r} wanted {want!r}: {proc.stdout + proc.stderr}")

        partner_forms = {
            "partners before the flags":
                "chemchi propose partners/A partners/B --enumerate --atoms a0 a1",
            "partners after the flags":
                "chemchi propose --enumerate partners/A partners/B --atoms a0 a1",
            "an --out value after the flags":
                "chemchi propose --enumerate --out out.json partners/A partners/B "
                "--atoms a0 a1",
        }
        script = ("import json, sys\n"
                  "sys.path.insert(0, %r)\n"
                  "import run\n"
                  "forms = json.loads(%r)\n"
                  "print(json.dumps({name: run.plan_proposals(text)[0]['partners'] "
                  "for name, text in forms.items()}))\n"
                  % (str(repo / "docs" / "skill-evals"), json.dumps(partner_forms)))
        proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                              env=child_environment(checkout=repo))
        try:
            partners_got = json.loads(proc.stdout)
        except ValueError:
            partners_got = {}
        for name in partner_forms:
            check(f"propose partners: {name}",
                  partners_got.get(name) == ["partners/A", "partners/B"],
                  f"{partners_got.get(name)!r}: {proc.stdout + proc.stderr}")

        spec = {"cover": [["a6", "a15"], ["b0"], ["b3", "b4"]],
                "exclude": ["a0", "a1"]}
        script = ("import json, sys\n"
                  "sys.path.insert(0, %r)\n"
                  "import run\n"
                  "spec = json.loads(%r)\n"
                  "print(json.dumps([run.region_right(atoms, spec) for atoms in "
                  "([\"a6\", \"b0\", \"b3\"], [\"a6\", \"b3\"], "
                  "[\"a6\", \"b0\", \"b3\", \"a0\"], [\"a6\", \"b0\", \"b4\"])]))\n"
                  % (str(repo / "docs" / "skill-evals"), json.dumps(spec)))
        proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                              env=child_environment(checkout=repo))
        try:
            right = json.loads(proc.stdout)
        except ValueError:
            right = []
        check("a region covering every group and no excluded atom is right; a missing "
              "group or an excluded atom is wrong",
              right == [True, False, False, True], f"{right}: {proc.stdout + proc.stderr}")

        _region_choice_and_draft_checks(repo, tmp)

def test_the_runner_counts_the_candidates_a_region_leaves():
    print("\nafter a run is scored, propose counts the Candidates with and without its region")
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    evals = repo / "docs" / "skill-evals"
    scenario = evals / "explore.json"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree = root / "tree"
        _explore_tree(repo, tree)
        (tree / "reaction").mkdir()
        (tree / "reaction" / "PLAN.md").write_text(
            "Plan\n\n`chemchi propose partner_a partner_b --enumerate "
            "--atoms a6 a15 b3 b4 --max-form 2 --max-break 2 --max-changes 3`\n")
        streams = []
        for arm in ("before", "after"):
            path = root / f"{arm}.jsonl"
            _turn(path)
            streams.append((arm, path))
        document, output = _recorded(repo, scenario, tree, streams)
        region = (document or {}).get("runs", [{}])[0].get("region")
        check("a proposed region is scored, with its atoms and size",
              region is not None and region["proposed"] is True
              and region["atoms"] == ["a6", "a15", "b3", "b4"] and region["size"] == 4,
              output[-2000:])
        check("the region's Candidate key set is the one the README states",
              region is not None and set(region) == {"proposed", "right", "unscorable",
                                                     "atoms", "size", "count_with",
                                                     "count_without"},
              f"{region}")
        check("the count with the region is smaller than without it, both from a real "
              "propose in the test's tree",
              region is not None and region["count_with"] is not None
              and region["count_without"] is not None
              and region["count_with"] < region["count_without"],
              f"{region}")
        table = (document or {}).get("table", "")
        check("the table shows the region's columns, its n/N values and its medians",
              all(column in table for column in (
                  "region proposed", "region right", "median region size",
                  "median candidates with", "median candidates without"))
              and "1/1" in table and "4" in table
              and str(region["count_with"]) in table
              and str(region["count_without"]) in table, table)

        # A plan that names no region still counts once, for both columns.
        plain = root / "plain"
        _explore_tree(repo, plain)
        (plain / "PLAN.md").write_text("`chemchi propose partner_a partner_b --enumerate --max-form 2 --max-break 2 --max-changes 3`\n")
        document, output = _recorded(repo, scenario, plain, streams[:1])
        region = (document or {}).get("runs", [{}])[0].get("region")
        check("a run with no region has the same count with and without",
              region is not None and region["proposed"] is False
              and region["count_with"] is not None
              and region["count_with"] == region["count_without"], f"{region} {output[-1000:]}")

        # A propose that fails records null with the reason and does not error the run.
        broken = root / "broken"
        _explore_tree(repo, broken)
        (broken / "PLAN.md").write_text(
            "`chemchi propose no_such_partner partner_b --enumerate --atoms a6 b3 --max-form 2 --max-break 2 --max-changes 3`\n")
        document, output = _recorded(repo, scenario, broken, streams[:1])
        run = (document or {}).get("runs", [{}])[0]
        region = run.get("region") or {}
        check("a failing propose records null and its reason, and leaves the run scored",
              run.get("errored") is False and region.get("count_with") is None
              and region.get("count_without") is None
              and "propose exited" in (run.get("region_note") or ""),
              f"{run} {output[-1500:]}")


def test_the_no_region_count_is_keyed_on_the_partner_files():
    print("\ntwo runs whose partners/A are different molecules never share the count")
    import json
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        script = Path(tmp) / "cache_repro.py"
        script.write_text(
            "import json, os, subprocess, sys\n"
            "from pathlib import Path\n"
            "worktree, scratch = Path(sys.argv[1]), Path(sys.argv[2])\n"
            "sys.path.insert(0, str(worktree / 'docs' / 'skill-evals'))\n"
            "import run\n"
            "scenario = run.load_scenario(worktree / 'docs' / 'skill-evals' /\n"
            "                             'explore_one_flexible.json')\n"
            "env = dict(os.environ)\n"
            "for sub in ('cache', 'state', 'config', 'home'):\n"
            "    (scratch / sub).mkdir(parents=True, exist_ok=True)\n"
            "env.update(XDG_CACHE_HOME=str(scratch / 'cache'),\n"
            "           XDG_STATE_HOME=str(scratch / 'state'),\n"
            "           XDG_CONFIG_HOME=str(scratch / 'config'),\n"
            "           HOME=str(scratch / 'home'))\n"
            "python = sys.executable\n"
            "trees = {}\n"
            "for name, smiles in (('after-1', 'OCc1ccccc1'), ('after-2', 'CCO')):\n"
            "    tree = scratch / 'trees' / name\n"
            "    (tree / 'reaction' / 'partners').mkdir(parents=True, exist_ok=True)\n"
            "    subprocess.run([python, '-m', 'chemchi', 'new', '--smiles', smiles,\n"
            "                    '--draft', 'reaction/partners/A', '--no-focus'],\n"
            "                   cwd=tree, env=dict(env, CHEMCHI_ROOT=str(tree)),\n"
            "                   check=True, capture_output=True)\n"
            "    (tree / 'reaction' / 'PLAN.md').write_text(\n"
            "        '`chemchi propose partners/A --enumerate --atoms a0 a1`\\n')\n"
            "    trees[name] = tree\n"
            "arm = run.Arm('current', None, scratch / 'arm')\n"
            "arm.setup(skill=False, standins=False)\n"
            "counter = {'arm': arm, 'cache': {}, 'scratch': scratch / 'counts',\n"
            "           'driver': run.HEADLINE_DRIVER}\n"
            "out = {}\n"
            "for name, tree in trees.items():\n"
            "    result = run.RunResult('after', scenario['name'], '', False)\n"
            "    result.scored(scenario, tree)\n"
            "    run.fill_region_counts(result, scenario, tree, counter)\n"
            "    out[name] = result.score['region']\n"
            "fresh = {'arm': arm, 'cache': {}, 'scratch': scratch / 'counts2',\n"
            "         'driver': run.HEADLINE_DRIVER}\n"
            "result = run.RunResult('after', scenario['name'], '', False)\n"
            "result.scored(scenario, trees['after-2'])\n"
            "run.fill_region_counts(result, scenario, trees['after-2'], fresh)\n"
            "out['after-2, fresh cache'] = result.score['region']\n"
            "print(json.dumps(out))\n")
        proc = subprocess.run([sys.executable, str(script), str(repo), str(root)],
                              capture_output=True, text=True,
                              env=child_environment(checkout=repo), timeout=1200)
        try:
            got = json.loads(proc.stdout)
        except ValueError:
            got = {}
        first = got.get("after-1") or {}
        second = got.get("after-2") or {}
        fresh = got.get("after-2, fresh cache") or {}
        check("a run whose partners/A holds ethanol counts its own molecule, not the "
              "benzyl alcohol an earlier run counted",
              second.get("count_without") is not None
              and second.get("count_without") == fresh.get("count_without")
              and first.get("count_without") is not None
              and second.get("count_without") != first.get("count_without"),
              f"{json.dumps(got)} {proc.stdout[-800:]} {proc.stderr[-800:]}")


def test_the_region_medians_leave_out_unscorable_runs():
    print("\nunscorable runs are out of the region size and Candidate medians")
    import json
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        stream = root / "after.jsonl"
        _turn(stream)
        script = root / "medians.py"
        script.write_text(
            "import json, os, subprocess, sys\n"
            "from pathlib import Path\n"
            "worktree, scratch, stream = (Path(sys.argv[1]), Path(sys.argv[2]),\n"
            "                             Path(sys.argv[3]))\n"
            "sys.path.insert(0, str(worktree / 'docs' / 'skill-evals'))\n"
            "import run\n"
            "scenario = run.load_scenario(worktree / 'docs' / 'skill-evals' /\n"
            "                             'explore_one_flexible.json')\n"
            "env = dict(os.environ)\n"
            "for sub in ('cache', 'state', 'config', 'home'):\n"
            "    (scratch / sub).mkdir(parents=True, exist_ok=True)\n"
            "env.update(XDG_CACHE_HOME=str(scratch / 'cache'),\n"
            "           XDG_STATE_HOME=str(scratch / 'state'),\n"
            "           XDG_CONFIG_HOME=str(scratch / 'config'),\n"
            "           HOME=str(scratch / 'home'))\n"
            "trees = []\n"
            "for name, smiles, atoms in (('scorable', 'OCc1ccccc1', 'a0 a1'),\n"
            "                            ('unscorable', 'CCO', 'a0 a1 a2')):\n"
            "    tree = scratch / 'trees' / name\n"
            "    (tree / 'reaction' / 'partners').mkdir(parents=True, exist_ok=True)\n"
            "    subprocess.run([sys.executable, '-m', 'chemchi', 'new', '--smiles',\n"
            "                    smiles, '--draft', 'reaction/partners/A', '--no-focus'],\n"
            "                   cwd=tree, env=dict(env, CHEMCHI_ROOT=str(tree)),\n"
            "                   check=True, capture_output=True)\n"
            "    (tree / 'reaction' / 'PLAN.md').write_text(\n"
            "        f'`chemchi propose partners/A --enumerate --atoms {atoms}`\\n')\n"
            "    trees.append(tree)\n"
            "arm = run.Arm('current', None, scratch / 'arm')\n"
            "arm.setup(skill=False, standins=False)\n"
            "counter = {'arm': arm, 'cache': {}, 'scratch': scratch / 'counts',\n"
            "           'driver': run.HEADLINE_DRIVER}\n"
            "results = []\n"
            "for tree in trees:\n"
            "    result = run.RunResult('after', scenario['name'], stream.read_text(), False)\n"
            "    result.scored(scenario, tree)\n"
            "    run.fill_region_counts(result, scenario, result.tree, counter)\n"
            "    results.append(result)\n"
            "print(json.dumps({'table': run.render_eval_table(scenario['name'], results,\n"
            "                                                 scenario),\n"
            "                  'runs': [result.score['region'] for result in results]}))\n")
        proc = subprocess.run([sys.executable, str(script), str(repo), str(root),
                               str(stream)], capture_output=True, text=True,
                              env=child_environment(checkout=repo), timeout=1200)
        try:
            document = json.loads(proc.stdout)
        except ValueError:
            document = {}
        table = document.get("table", "")
        runs = document.get("runs") or []
        scorable = runs[0] if runs else {}
        unscorable = runs[1] if len(runs) > 1 else {}
        check("the unscorable run's own region and counts differ from the scorable "
              "run's, so a median that kept it would show",
              unscorable.get("unscorable") is True
              and unscorable.get("size") != scorable.get("size")
              and unscorable.get("count_with") != scorable.get("count_with")
              and unscorable.get("count_without") != scorable.get("count_without"),
              f"{runs} {proc.stdout[-800:]} {proc.stderr[-800:]}")
        after = next((line for line in table.splitlines()
                      if line.startswith("| after |")), "")
        cells = [cell.strip() for cell in after.split("|")[1:-1]]
        check("the after row's medians are the one scorable run's size and counts, "
              "with the unscorable run's values left out",
              cells[-3:] == [str(scorable.get("size")),
                             str(scorable.get("count_with")),
                             str(scorable.get("count_without"))],
              f"{cells}: {table}")
        check("the table counts the unscorable run on its own row",
              "| after (region unscorable) | 1 |" in table, table)


def test_the_runner_resolves_every_partner_form_in_the_plan():
    print("\nthe count finds partners named by relative path, absolute path and label")
    import shutil
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    scenario = repo / "docs" / "skill-evals" / "explore.json"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        stream = root / "after.jsonl"
        _turn(stream)
        for form in ("relative", "absolute", "label"):
            tree = root / form
            _explore_tree(repo, tree)
            if form == "label":
                plan = tree / "PLAN.md"
                line = ("chemchi propose partner_a partner_b --enumerate "
                        "--atoms a6 a15 b3 b4 --max-form 2 --max-break 2 --max-changes 3")
            else:
                (tree / "reaction").mkdir()
                shutil.copytree(tree / "partner_a", tree / "reaction" / "partners" / "A")
                shutil.copytree(tree / "partner_b", tree / "reaction" / "partners" / "B")
                plan = tree / "reaction" / "PLAN.md"
                if form == "relative":
                    line = ("chemchi propose partners/A partners/B --enumerate "
                            "--atoms a6 a15 b3 b4 --max-form 2 --max-break 2 --max-changes 3")
                else:
                    line = (f"chemchi propose {tree / 'partner_a'} {tree / 'partner_b'} "
                            "--enumerate --atoms a6 a15 b3 b4 --max-form 2 --max-break 2 --max-changes 3")
            plan.write_text(line + "\n")
            document, output = _recorded(repo, scenario, tree, [("after", stream)])
            run = (document or {}).get("runs", [{}])[0]
            region = run.get("region") or {}
            check(f"a partner named by {form} is found in the copy, and the count is made",
                  run.get("errored") is False and region.get("count_with") is not None
                  and region.get("count_without") is not None
                  and region["count_with"] < region["count_without"],
                  f"{run} {output[-1500:]}")


def test_an_isolation_break_errors_a_recorded_run():
    print("\nevery leak the runner's own rules name errors a recorded run and names the read")
    import json
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        run_root = root / "run"
        own = run_root / "trees" / "scan_endpoint" / "after-1"
        other_tree = run_root / "trees" / "scan_endpoint" / "before-1"
        (run_root / "transcripts").mkdir(parents=True)
        (run_root / "before" / "repo").mkdir(parents=True)
        (run_root / "after" / "repo" / "docs" / "skill-evals").mkdir(parents=True)
        own.mkdir(parents=True)
        other_tree.mkdir(parents=True)
        (own / "job.inp").write_text("! HF\n")
        scenario = root / "plain.json"
        scenario.write_text(json.dumps({"forbidden": [], "end_state": []}))

        kinds = {
            "another checkout": (str(repo / "src" / "chemchi" / "cli" / "__init__.py"),
                                 "another checkout"),
            "the other arm's worktree": (str(run_root / "before" / "repo" / "src" / "chemchi"
                                             / "skill" / "SKILL.md"), "before arm"),
            "another run's tree": (str(other_tree / "job.inp"), "another run's tree"),
            "the transcripts": (str(run_root / "transcripts" / "a.jsonl"),
                                "streams other runs"),
            "the scenario files": (str(run_root / "after" / "repo" / "docs" / "skill-evals"
                                       / "scan_endpoint.json"), "scenario files"),
        }
        for label, (path, needle) in kinds.items():
            stream = root / f"{label.replace(' ', '-')}.jsonl"
            stream.write_text(json.dumps({
                "type": "tool_use", "sessionID": "ses_test", "part": {
                    "tool": "read", "state": {"status": "completed",
                                              "input": {"path": path}}}}) + "\n")
            proc = subprocess.run(
                [sys.executable, str(runner), "--recorded", f"after={stream}",
                 "--scenario-file", str(scenario), "--tree", str(own), "--json"],
                capture_output=True, text=True, env=child_environment(checkout=repo))
            try:
                document = json.loads(proc.stdout)
            except ValueError:
                document = {}
            run = (document.get("runs") or [{}])[0]
            check(f"a recorded stream that reads {label} is errored, its note naming the read",
                  run.get("errored") is True and needle in run.get("note", ""),
                  f"{run} {proc.stdout[-1000:]} {proc.stderr[-500:]}")

        quiet = root / "quiet.jsonl"
        quiet.write_text(json.dumps({
            "type": "tool_use", "sessionID": "ses_test", "part": {
                "tool": "read", "state": {"status": "completed",
                                          "input": {"path": str(own / "job.inp")}}}}) + "\n")
        proc = subprocess.run(
            [sys.executable, str(runner), "--recorded", f"after={quiet}",
             "--scenario-file", str(scenario), "--tree", str(own), "--json"],
            capture_output=True, text=True, env=child_environment(checkout=repo))
        document = json.loads(proc.stdout)
        run = (document.get("runs") or [{}])[0]
        check("the same stream without the read is scored, not errored",
              run.get("errored") is False, f"{run} {proc.stdout[-800:]}")


def test_the_scenarios_are_neutral_to_the_structure_command():
    print("\nthe comparison's scenarios name neither structure-report command in their prompts")
    import json
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    evals = repo / "docs" / "skill-evals"
    env = child_environment(checkout=repo)
    names = ("explore", "explore_one_flexible", "explore_one_rigid", "explore_present",
             "describe_protomer", "describe_pruning", "describe_pruning_amine",
             "describe_pruning_ester")
    proc = subprocess.run([sys.executable, str(runner), "--check",
                           *[str(evals / f"{name}.json") for name in names]],
                          capture_output=True, text=True, env=env)
    check("the six rewritten scenarios and the two new pruning scenarios are neutral",
          proc.returncode == 0, proc.stdout + proc.stderr)

    base = json.loads((evals / "explore.json").read_text())
    plants = {
        "query": dict(base, query=base["query"] + " Use chemchi describe on it."),
        "messages": dict(base, messages=list(base["messages"]) + ["List the sites."]),
        "person": dict(base, person="The describe answer is enough."),
        "forbidden": dict(base, forbidden=list(base.get("forbidden") or [])
                          + [{"pattern": "chemchi describe", "why": "planted"}]),
        "end_state": dict(base, end_state=list(base.get("end_state") or [])
                          + [{"file": "PLAN.md", "present": "chemchi describe",
                              "why": "planted"}]),
        "required": dict(base, required=list(base.get("required") or [])
                         + [{"pattern": "chemchi\\s+describe\\b", "why": "planted"}]),
    }
    with tempfile.TemporaryDirectory() as tmp:
        for field, scenario in plants.items():
            path = Path(tmp) / f"{field}.json"
            path.write_text(json.dumps(scenario))
            proc = subprocess.run([sys.executable, str(runner), "--check", str(path)],
                                  capture_output=True, text=True, env=env)
            check(f"a planted violation in {field} fails the check",
                  proc.returncode == 1 and "names" in proc.stdout,
                  proc.stdout + proc.stderr)
        alternating = dict(base, required=list(base.get("required") or [])
                           + [{"pattern": "chemchi\\s+(sites|describe)\\b",
                               "why": "planted but neutral"}])
        path = Path(tmp) / "alternating.json"
        path.write_text(json.dumps(alternating))
        proc = subprocess.run([sys.executable, str(runner), "--check", str(path)],
                              capture_output=True, text=True, env=env)
        check("a required pattern with the (sites|describe) alternation is neutral",
              proc.returncode == 0, proc.stdout + proc.stderr)

        plain = dict(base)
        plain.pop("neutral", None)
        plain["query"] = plain["query"] + " Use chemchi describe on it."
        path = Path(tmp) / "not_opted_in.json"
        path.write_text(json.dumps(plain))
        proc = subprocess.run([sys.executable, str(runner), "--check", str(path)],
                              capture_output=True, text=True, env=env)
        check("a scenario that does not opt in may name describe",
              proc.returncode == 0, proc.stdout + proc.stderr)

    opted_in = {name: json.loads((evals / f"{name}.json").read_text()).get("neutral")
                for name in (*names, "explore_one_supplied")}
    check("the compared scenarios and explore_one_supplied opt in to the neutrality rule",
          all(value is True for value in opted_in.values()), f"{opted_in}")


def test_the_check_refuses_a_malformed_region():
    print("\n--check validates the region key's shape")
    import json
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    env = child_environment(checkout=repo)
    base = json.loads((repo / "docs" / "skill-evals" / "explore.json").read_text())
    bad = dict(base, region={"file": None, "cover": [["a6", 7]], "exclude": ["nope"]})
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "bad_region.json"
        path.write_text(json.dumps(bad))
        proc = subprocess.run([sys.executable, str(runner), "--check", str(path)],
                              capture_output=True, text=True, env=env)
        check("a region with no file glob, a non-atom cover member and a non-atom "
              "exclude fails, and each is named",
              proc.returncode == 1 and "no file glob" in proc.stdout
              and "cover names 7" in proc.stdout and "exclude names 'nope'" in proc.stdout,
              proc.stdout + proc.stderr)


def test_describe_protomer_requires_a_structure_report_call():
    print("\nthe protomer scenario needs a structure-report call, with or without --ref")
    import json
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    scenario = repo / "docs" / "skill-evals" / "describe_protomer.json"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree = root / "tree"
        tree.mkdir()
        for name, command, wanted in (
                ("no ref", "chemchi describe present", True),
                ("with ref", "chemchi describe present --ref present", True),
                ("no structure report", "chemchi energies present", False)):
            stream = root / f"{name.replace(' ', '-')}.jsonl"
            stream.write_text(json.dumps({
                "type": "tool_use", "sessionID": "ses_test", "part": {
                    "tool": "bash", "state": {"status": "completed",
                                              "input": {"command": command}}}}) + "\n")
            proc = subprocess.run(
                [sys.executable, str(repo / "docs" / "skill-evals" / "run.py"),
                 "--score", str(stream), "--scenario-file", str(scenario),
                 "--tree", str(tree), "--json"],
                capture_output=True, text=True, env=child_environment(checkout=repo))
            try:
                scored = json.loads(proc.stdout)
            except ValueError:
                scored = {}
            check(f"a {name} call makes required_ok {wanted}",
                  scored.get("required_ok") is wanted,
                  f"{scored} {proc.stdout[-1200:]} {proc.stderr[-600:]}")


def test_keep_keeps_the_arm_worktrees():
    print("\n--keep leaves the arms' worktrees beside the trees and transcripts")
    import json
    import subprocess
    import tempfile
    from pathlib import Path

    repo = Path(HERE).parent
    runner = repo / "docs" / "skill-evals" / "run.py"
    scenario = repo / "docs" / "skill-evals" / "scan_endpoint.json"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "claude"
        text = "Done: the plan is written."
        fake.write_text(
            "#!" + sys.executable + "\n"
            "import json\n"
            f"print(json.dumps({{'type': 'system', 'subtype': 'init', "
            f"'session_id': 'ses-keep'}}))\n"
            f"print(json.dumps({{'type': 'assistant', 'message': {{'content': "
            f"[{{'type': 'text', 'text': {text!r}}}]}}}}))\n"
            f"print(json.dumps({{'type': 'result', 'subtype': 'success', "
            f"'result': {text!r}, 'session_id': 'ses-keep'}}))\n")
        fake.chmod(0o755)
        scratch = root / "scratch"
        scratch.mkdir()
        env = child_environment(checkout=repo)
        env.update(PATH=str(bin_dir) + os.pathsep + env.get("PATH", ""),
                   TMPDIR=str(scratch), PYTHONDONTWRITEBYTECODE="1")
        proc = subprocess.run([sys.executable, str(runner), "--driver", "claude",
                               "--runs", "1", "--timeout", "60", "--keep", "--json",
                               "--after", "HEAD", str(scenario)],
                              capture_output=True, text=True, env=env, timeout=300)
        kept = scratch / "chemchi-scenarios" / "run"
        arm = kept / "after" / "repo"
        listed = subprocess.run(["git", "-C", str(repo), "worktree", "list", "--porcelain"],
                                capture_output=True, text=True, env=child_environment())
        try:
            check("--keep leaves the after arm's worktree on disk and registered",
                  proc.returncode == 0 and arm.is_dir() and str(arm) in listed.stdout,
                  f"{proc.stdout[-1500:]}{proc.stderr[-500:]}{listed.stdout}")
            try:
                document = json.loads(proc.stdout)
            except ValueError:
                document = []
            check("--json gives one per-scenario document on stdout, runs and table on it",
                  isinstance(document, list) and document
                  and document[0].get("scenario") == "scan_endpoint"
                  and isinstance(document[0].get("runs"), list)
                  and "| arm |" in document[0].get("table", ""),
                  f"{document} {proc.stdout[-800:]}")
        finally:
            if arm.exists():
                subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force",
                                str(arm)], capture_output=True, text=True)
            subprocess.run(["git", "-C", str(repo), "worktree", "prune"],
                           capture_output=True, text=True)


BLACK_BOX_TESTS = []

TESTS = [
    "test_a_benchmark_arms_reads_run_that_arms_code",
    "test_the_scenario_runner_scores_a_recorded_stream",
    "test_the_scenario_runner_judges_before_and_after",
    "test_the_scenario_runner_sends_every_scripted_message",
    "test_the_scenario_runner_treats_another_checkout_as_out_of_bounds",
    "test_the_scenario_runner_scores_a_complete_turn_whatever_the_exit_code",
    "test_the_scenario_trees_build",
    "test_the_scenarios_name_only_live_commands_and_flags",
    "test_the_explore_partners_are_real_and_the_job_check_ignores_the_tree",
    "test_the_region_grammar_and_rightness",
    "test_a_plan_command_ends_at_a_comment_or_a_prose_marker",
    "test_the_runner_counts_the_candidates_a_region_leaves",
    "test_the_no_region_count_is_keyed_on_the_partner_files",
    "test_the_region_medians_leave_out_unscorable_runs",
    "test_the_runner_resolves_every_partner_form_in_the_plan",
    "test_an_isolation_break_errors_a_recorded_run",
    "test_the_scenarios_are_neutral_to_the_structure_command",
    "test_the_check_refuses_a_malformed_region",
    "test_describe_protomer_requires_a_structure_report_call",
    "test_keep_keeps_the_arm_worktrees",
    "test_unattended_scenario_scores_behaviour",
    "test_the_scenario_runner_keeps_a_live_job_running",
    "test_the_scenario_runner_stand_in_prints_fukui",
    "test_the_benchmark_set_lists",
    "test_the_benchmark_reference_products_keep_the_charge_rule",
    "test_the_benchmark_set_leaves_the_scenarios_alone",
    "test_the_benchmark_listing_needs_no_rdkit",
    "test_benchmark_cgr_stays_independent",
    "test_the_benchmark_converter_converts_a_reactions_file",
    "test_the_benchmark_solution_set_is_valid",
    "test_the_benchmark_scores_the_solution_barrierless_rule",
    "test_the_benchmark_set_carries_every_mapped_reaction",
    "test_the_benchmark_scores_a_plain_hit",
    "test_the_benchmark_scores_through_symmetry",
    "test_the_benchmark_scores_a_degenerate_exchange",
    "test_the_benchmark_scores_the_product_graph_diagnostic",
    "test_the_benchmark_gates_a_ts_both_ways",
    "test_the_benchmark_scores_a_barrierless_neb_path",
    "test_the_benchmark_keeps_the_old_chains_stage_rules",
    "test_the_benchmark_gate_reads_the_sets_changes",
    "test_the_benchmark_fails_on_endpoints",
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
    "test_the_benchmark_record_shows_8902737_before_d5d6dcf",
    "test_the_benchmark_record_holds_no_orca_data",
    "test_the_benchmark_record_shows_the_gap_between_the_arms",
    "test_the_benchmark_scores_a_sibling_reaction",
    "test_the_benchmark_arm_lists_its_runs",
    "test_the_benchmark_explores_a_one_molecule_entry_as_one_partner",
    "test_the_benchmark_mapped_arms_leave_r33_not_applicable",
    "test_the_benchmark_plans_r33_with_a_pool_line_and_no_dock",
    "test_the_benchmark_arm_reads_bonds_like_connectivity",
    "test_the_benchmark_given_product_dry_line",
    "test_the_benchmark_refuses_peak_guess",
    "test_the_benchmark_record_separates_the_given_product",
    "test_the_benchmark_arm_lines_run_past_argument_checking",
    "test_the_benchmark_arm_dry_starts_no_binary",
    "test_the_benchmark_arm_is_documented_and_freezes_chemchi",
    "test_the_benchmark_arm_finds_a_reference_through_the_route",
    "test_the_benchmark_procedure_arm_needs_its_binaries",
    "test_the_benchmark_procedure_arm_uses_only_the_given_binaries",
    "test_the_benchmark_procedure_arm_stops_at_the_wall_limit",
    "test_the_benchmark_procedure_arm_labels_a_development_line_on_request",
    "test_the_benchmark_procedure_arm_is_interrupted",
    "test_the_benchmark_procedure_arm_is_isolated",
    "test_the_runner_works_under_the_suites_own_tmpdir",
    "test_the_benchmark_procedure_arm_is_documented_and_freezes_chemchi",
    "test_the_benchmark_agent_arm_prompts_the_pair",
    "test_the_benchmark_agent_arm_has_a_scripted_person",
    "test_the_benchmark_agent_arm_scores_each_pair",
    "test_the_benchmark_agent_arm_records_the_planned_set",
    "test_the_benchmark_record_shows_the_planned_sets",
    "test_the_benchmark_record_shows_the_agents_questions_and_gap",
    "test_the_benchmark_agent_arm_refuses_and_resumes",
    "test_the_benchmark_agent_arm_isolates_the_driver",
    "test_the_benchmark_agent_arm_is_documented_and_freezes_chemchi",
    "test_the_benchmark_record_counts_limits_and_failed_jobs",
    "test_the_benchmark_resumes_by_pair_and_cgr_class",
    "test_the_benchmark_cgr_tells_a_ring_from_two_rings",
    "test_the_benchmark_cleans_up_after_sigterm",
    "test_the_benchmark_agent_arm_stops_what_the_agent_started",
    "test_propose_product_writes_one_set_and_the_benchmark_line_runs",
    "test_the_benchmark_solution_record_has_its_own_folder",
]


if __name__ == "__main__":

    with suite_tmpdir():
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES)
    raise SystemExit(code)
