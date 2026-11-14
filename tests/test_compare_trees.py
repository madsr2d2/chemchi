"""The checked-in tree comparer: its matrix, its output and its exit status,
tested through the tool itself, as the suites run commands.

    python tests/test_compare_trees.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    CHECKOUT,
    FAILURES,
    check,
    child_environment,
    run_script,
)

import compare_trees


COMMAND_NAMES = {command.name for command in compare_trees.COMMANDS}

def _tool(checkout=None, *arguments, env=None, timeout=900, cwd=None):
    """Run the comparer as a process, the way a reviewer runs it."""
    checkout = Path(checkout or CHECKOUT)
    software = child_environment(checkout)
    if env:
        software.update(env)
    done = subprocess.run(
        [sys.executable, str(Path(checkout) / "tests" / "compare_trees.py"), *arguments],
        cwd=str(cwd or checkout), env=software, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    return done.returncode, done.stdout, done.stderr


def _copy_src(base, name, edits=()):
    """A directory holding `src/orcamon`, a copy of the checkout's own `src`,
    with each `(relative path, old text, new text)` edit applied."""
    target = Path(base) / name
    shutil.copytree(Path(CHECKOUT) / "src", target / "src",
                    ignore=shutil.ignore_patterns("__pycache__"))
    for relative, old, new in edits:
        path = target / relative
        text = path.read_text()
        if old not in text:
            raise AssertionError(f"the planted edit's text is not in {relative}: {old!r}")
        path.write_text(text.replace(old, new, 1))
    return target


def _copy_checkout(base, name, edits=()):
    """A checkout holding `src` and the comparer with its `support` package,
    so a test can run the tool from inside it (or plant a tool change)."""
    target = Path(base) / name
    shutil.copytree(Path(CHECKOUT) / "src", target / "src",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(Path(CHECKOUT) / "tests" / "support", target / "tests" / "support",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(Path(CHECKOUT) / "tests" / "compare_trees.py",
                 target / "tests" / "compare_trees.py")
    for relative, old, new in edits:
        path = target / relative
        text = path.read_text()
        if old not in text:
            raise AssertionError(f"the planted edit's text is not in {relative}: {old!r}")
        path.write_text(text.replace(old, new, 1))
    return target


def _compare_summary(output):
    lines = [line for line in output.strip().splitlines() if line.strip()]
    match = re.fullmatch(r"(\d+) invocation\(s\), (\d+) difference\(s\)", lines[-1] if lines else "")
    return (int(match.group(1)), int(match.group(2))) if match else (None, None)


def _listed(checkout=None):
    code, out, err = _tool(checkout, "--list")
    return code, out.splitlines(), err


def _poisoned_path(directory):
    """Programs a real run must never reach; each writes its marker."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / "ran"
    for program in ("orca", "xtb", "crest", "ssh", "squeue", "sinfo", "scancel",
                    "mpirun"):
        script = directory / program
        script.write_text(f"#!/bin/sh\necho {program} >> {marker}\nexit 1\n")
        script.chmod(0o755)
    return marker


def _live_helper_token(token=None):
    """Whether any live process's command line holds the helper token."""
    wanted = (token or compare_trees.TUI_HELPER_TOKEN).encode()
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            command = (entry / "cmdline").read_bytes().replace(b"\0", b" ")
        except OSError:
            continue
        if wanted in command:
            return True
    return False


def _cases_for(names):
    return compare_trees.matrix_cases(set(names))


def test_compare_trees_every_command_has_a_matrix_entry():
    print("\nthe matrix's command names equal COMMANDS's names")
    check("every command has an entry", set(compare_trees.MATRIX) == COMMAND_NAMES,
          f"matrix only {sorted(set(compare_trees.MATRIX) - COMMAND_NAMES)}, "
          f"commands only {sorted(COMMAND_NAMES - set(compare_trees.MATRIX))}")
    check("every entry has at least one case",
          all(_cases_for([name]) for name in COMMAND_NAMES))

    print("\na dummy name added to COMMANDS in a copy makes the check fail")
    with tempfile.TemporaryDirectory() as tmp:
        copy = _copy_checkout(
            tmp, "dummy",
            [("src/orcamon/cli/commands/__init__.py",
              "    skill_command.COMMAND,\n]",
              "    skill_command.COMMAND,\n"
              "    type(skill_command.COMMAND)('dummy', 'x', 'x', lambda p: None, "
              "lambda a: None),\n]")])
        software = child_environment(copy)
        done = subprocess.run(
            [sys.executable, "-c",
             "import compare_trees as c; print(sorted(set(c.MATRIX) ^ "
             "{x.name for x in c.COMMANDS}))"],
            cwd=str(copy / "tests"), env=software, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        check("the copy's check names the dummy command",
              done.returncode == 0 and "dummy" in done.stdout,
              (done.stdout + done.stderr)[-500:])


def test_compare_trees_a_tree_compared_with_itself_shows_no_difference():
    print("\nthe checkout compared with itself over the full matrix")
    with tempfile.TemporaryDirectory() as tmp:
        marker = _poisoned_path(Path(tmp) / "bin")
        env = dict(os.environ)
        env["PATH"] = f"{Path(tmp) / 'bin'}{os.pathsep}{env.get('PATH', '')}"
        # The poisoned directory also stands first among the machine's program
        # directories, where a real `squeue` or `mpirun` would sit.
        env["ORCAMON_COMPARE_SYSTEM_PATH"] = f"{Path(tmp) / 'bin'}:/usr/bin:/bin"
        code, out, err = _tool(None, str(CHECKOUT), env=env)
        invocations, differences = _compare_summary(out)
        listed_code, listed, _ = _listed()
        listed_cases = [line for line in listed if not line.startswith("note")]
        check("the run exits 0", code == 0, err[-800:])
        check("no invocation differs", differences == 0, out[-2000:])
        check("the summary counts the whole matrix",
              invocations == len(listed_cases) and invocations >= 4 * len(COMMAND_NAMES),
              f"{invocations} invocations, {len(listed_cases)} listed, "
              f"{len(COMMAND_NAMES)} commands")
        check("no real orca, xtb, crest, ssh, scheduler or mpirun ran",
              not marker.exists(),
              marker.read_text() if marker.exists() else "")
        check("--list itself exits 0", listed_code == 0)


def test_compare_trees_a_planted_difference_is_reported():
    print("\nfour planted differences, each named with its command")
    edits = [
        ("src/orcamon/core/reads.py",
         "lines = [render_plain(report)]",
         'lines = [render_plain(report), "PLANTED TEXT"]'),
        ("src/orcamon/cli/commands/conv.py",
         'doc = {"job": job.label, "cycles": rows}',
         'doc = {"job": job.label, "cycles": rows, "planted": "PLANTED JSON"}'),
        ("src/orcamon/cli/commands/_shared.py",
         "        except (ResolveError, UsageError) as exc:\n"
         "            return error(str(exc))",
         "        except (ResolveError, UsageError) as exc:\n"
         "            error(str(exc))\n"
         "            return 1"),
        ("src/orcamon/cli/commands/files.py",
         'HELP = "a job directory\'s files grouped by kind: counts and bytes"',
         'HELP = "PLANTED HELP"'),
        ("src/orcamon/cli/commands/conv.py",
         "p.add_argument(\"--last\", type=int, default=10,",
         "p.add_argument(\"--last\", type=int, default=11,"),
    ]
    names = ["show", "conv", "geom", "files"]
    with tempfile.TemporaryDirectory() as tmp:
        old = _copy_src(tmp, "old")
        new = _copy_src(tmp, "new", edits)
        arguments = [str(old), str(new)]
        for name in names:
            arguments += ["--only", name]
        code, out, err = _tool(None, *arguments, env=None)
        check("the run exits 1", code == 1, err[-800:])
        check("the changed text line is shown under show",
              "case: show" in out and "PLANTED TEXT" in out, out[:2000])
        check("the changed JSON value is shown under conv",
              "case: conv" in out and "PLANTED JSON" in out, out[:2000])
        check("the changed usage exit code is shown under geom",
              "case: geom:usage-no-job" in out and "stream: exit" in out
              and "\n-2\n" in out and "\n+1\n" in out, out[:4000])
        check("the changed --help line is shown under files",
              "case: files:help" in out and "PLANTED HELP" in out, out[:4000])
        check("the changed flag default is in the parser comparison",
              "case: parser[conv,files,geom,show]" in out and '"last"' in out
              and "OLD" in out and "NEW" in out, out[:4000])


def test_compare_trees_a_git_ref_resolves():
    print("\na committed ref compared with an edited working tree")
    with tempfile.TemporaryDirectory() as tmp:
        repo = _copy_checkout(tmp, "repo")
        environment = child_environment(repo)
        for command in (["git", "init", "-q"],):
            subprocess.run(command, cwd=str(repo), env=environment, check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        subprocess.run(["git", "config", "user.email", "test@example.invalid"],
                       cwd=str(repo), env=environment, check=True)
        subprocess.run(["git", "config", "user.name", "test"],
                       cwd=str(repo), env=environment, check=True)
        subprocess.run(["git", "add", "."], cwd=str(repo), env=environment, check=True)
        subprocess.run(["git", "commit", "-qm", "fixture"], cwd=str(repo),
                       env=environment, check=True)
        before = subprocess.run(["git", "worktree", "list"], cwd=str(repo),
                                env=environment, text=True,
                                stdout=subprocess.PIPE).stdout
        show = repo / "src" / "orcamon" / "core" / "reads.py"
        show.write_text(show.read_text().replace(
            "lines = [render_plain(report)]",
            'lines = [render_plain(report), "PLANTED REF"]', 1))
        code, out, err = _tool(repo, "HEAD", "--only", "show")
        after = subprocess.run(["git", "worktree", "list"], cwd=str(repo),
                               env=environment, text=True,
                               stdout=subprocess.PIPE).stdout
        check("the working tree's edit is reported", code == 1 and "PLANTED REF" in out,
              (out + err)[-2000:])
        check("the run added no worktree", before == after, after)

        code, out, err = _tool(repo, "not-a-ref", "--only", "show")
        check("an unresolvable ref exits 2", code == 2, err[-500:])
        check("it says one line on stderr", len(err.strip().splitlines()) == 1, err)
        check("it prints no result", out == "", out)


def test_compare_trees_only_and_list():
    print("\n--only limits the run, and every reported case names the command")
    code, listed, err = _listed()
    check("--list exits 0", code == 0, err)
    check("--list prints command lines",
          any("--root" in line and " show " in line for line in listed))

    cases = _cases_for(["show"])
    code, out, err = _tool(None, str(CHECKOUT), "--only", "show")
    invocations, differences = _compare_summary(out)
    check("--only show runs only show's cases",
          code == 0 and invocations == len(cases) and differences == 0,
          f"{invocations} of {len(cases)}; {err[-500:]}")

    with tempfile.TemporaryDirectory() as tmp:
        old = _copy_src(tmp, "old")
        new = _copy_src(tmp, "new", [(
            "src/orcamon/core/reads.py",
            "lines = [render_plain(report)]",
            'lines = [render_plain(report), "PLANTED ONLY"]')])
        code, out, err = _tool(None, str(old), str(new), "--only", "show")
        cases_in_blocks = re.findall(r"^case: (.*)$", out, re.MULTILINE)
        check("the difference is reported", code == 1 and "PLANTED ONLY" in out,
              (out + err)[-1500:])
        check("every reported case names show",
              bool(cases_in_blocks) and all("show" in case for case in cases_in_blocks),
              cases_in_blocks)

    code, out, err = _tool(None, str(CHECKOUT), "--only", "not-a-command")
    check("an unknown --only name exits 2", code == 2, err[-500:])


def test_compare_trees_a_changed_write_is_reported_as_a_file_difference():
    print("\na writer's changed file content is one file difference")
    with tempfile.TemporaryDirectory() as tmp:
        old = _copy_src(tmp, "old")
        new = _copy_src(tmp, "new", [(
            "src/orcamon/core/draft.py",
            'content = (f"# orcamon draft: {note}\\n" + written_text[:start]',
            'content = (f"# orcamon draft: {note} PLANTED WRITE\\n" + written_text[:start]')])
        code, out, err = _tool(None, str(old), str(new), "--only", "derive")
        check("the run exits 1", code == 1, err[-500:])
        check("the difference names the written file",
              "stream: file derived/job.inp" in out, out[:3000])
        check("the file diff shows the planted line", "PLANTED WRITE" in out,
              out[:3000])


def test_compare_trees_a_changed_remote_refusal_is_reported():
    print("\na remote-refused command's changed refusal is a difference")
    with tempfile.TemporaryDirectory() as tmp:
        old = _copy_src(tmp, "old")
        new = _copy_src(tmp, "new", [(
            "src/orcamon/cli/commands/_shared.py",
            "works only on a local root for now",
            "PLANTED REMOTE refusal")])
        code, out, err = _tool(None, str(old), str(new), "--only", "check")
        check("the run exits 1", code == 1, err[-500:])
        check("the remote case is the one reported",
              "case: check:remote" in out, out[:3000])
        check("the planted refusal is shown", "PLANTED REMOTE" in out, out[:3000])


def test_compare_trees_the_stand_in_tui_is_compared():
    print("\nview against the stand-in live TUI, and no helper outlives the run")
    token = f"{compare_trees.TUI_HELPER_TOKEN} {os.getpid()}"
    check("no helper with this run's token runs before the test",
          not _live_helper_token(token))
    with tempfile.TemporaryDirectory() as tmp:
        old = _copy_src(tmp, "old")
        new = _copy_src(tmp, "new", [(
            "src/orcamon/cli/commands/view.py",
            'lines = [f"TUI pid {doc[\'pid\']} on {doc[\'host\']}, watching {where}, "',
            'lines = [f"PLANTED TUI TUI pid {doc[\'pid\']} on {doc[\'host\']}, '
            'watching {where}, "')])
        code, out, err = _tool(None, str(old), str(new), "--only", "view",
                               env={"ORCAMON_COMPARE_TUI_TOKEN": token})
        check("the run exits 1", code == 1, err[-500:])
        check("the stand-in case is reported",
              "case: view" in out and "PLANTED TUI" in out, out[:3000])
        check("no stand-in helper outlives the run", not _live_helper_token(token))


def test_compare_trees_list_shows_remote_tui_and_writer_cases():
    print("\nthe matrix lists a remote case per command, view's TUI case and "
          "a file comparison per writer")
    code, lines, err = _listed()
    check("--list exits 0", code == 0, err)
    remote = [line for line in lines if line.startswith("remote")]
    missing_remote = []
    missing_files = []
    for name in sorted(COMMAND_NAMES):
        pattern = re.compile(r"^remote(?:\+files)?\s+--root 'fakehost:<ROOT>' " + re.escape(name) + r"\b")
        if not any(pattern.match(line) for line in lines):
            missing_remote.append(name)
        if compare_trees.MATRIX[name].writer:
            writer = re.compile(r"^\S*\+files\s+--root '<ROOT>' " + re.escape(name) + r"\b")
            if not any(writer.match(line) for line in lines):
                missing_files.append(name)
    check("every command has a remote case", not missing_remote, missing_remote)
    check("every writer has a file-compared case", not missing_files, missing_files)
    check("view has a stand-in TUI case",
          any(line.startswith("tui") and " view" in line for line in lines), lines[:5])
    check("the remote set is not vacuous", len(remote) >= len(COMMAND_NAMES))


def test_compare_trees_a_timed_out_case_is_a_difference():
    print("\na case over the invocation timeout is reported, not waited on")
    with tempfile.TemporaryDirectory() as tmp:
        old = _copy_src(tmp, "old")
        new = _copy_src(tmp, "new", [(
            "src/orcamon/core/reads.py",
            "    report = build_report(job)",
            "    import time\n    time.sleep(5)\n    report = build_report(job)")])
        checkout = _copy_checkout(tmp, "tool", [(
            "tests/compare_trees.py",
            "INVOCATION_TIMEOUT_S = 120.0",
            "INVOCATION_TIMEOUT_S = 0.5")])
        code, out, err = _tool(checkout, str(old), str(new), "--only", "show")
        check("the run exits 1", code == 1, (out + err)[-600:])
        check("the timed-out case is a difference", "stream: timeout" in out,
              out[:3000])
        check("the case names show", "case: show" in out, out[:3000])


def test_compare_trees_list_with_two_only_names():
    print("\n--list with two --only names lists both and exits 0")
    code, out, err = _tool(None, "--list", "--only", "show", "--only", "conv")
    check("--list exits 0", code == 0, err[-800:])
    check("both commands are listed",
          " show " in out and " conv " in out and "parser" in out, out[-800:])


def test_compare_trees_a_missing_job_refusal_is_compared():
    print("\na command whose jobs are positionals has its missing-job refusal compared")
    with tempfile.TemporaryDirectory() as tmp:
        old = _copy_src(tmp, "old")
        new = _copy_src(tmp, "new", [(
            "src/orcamon/cli/commands/compare.py",
            "        if not atoms:\n            raise\n",
            '        if not atoms:\n            raise UsageError("PLANTED no such job")\n')])
        code, out, err = _tool(None, str(old), str(new), "--only", "compare")
        check("the run exits 1", code == 1, (out + err)[-1500:])
        check("the planted refusal is in a compare block",
              "PLANTED no such job" in out and "case: compare:usage-no-job" in out,
              out[:3000])
    code, out, err = _tool(None, "--list", "--only", "wait")
    check("wait runs on its fixture job",
          any(" wait " in line and "opt_done" in line for line in out.splitlines()),
          out[-800:])


def test_compare_trees_liveness_reads_the_process_table():
    # Whether a real `squeue` answered is visible only in a case's own output,
    # which the tool prints solely when the trees differ, so this runs one case
    # through the tool's `run_case` and reads its `ls --json` answer.
    print("\nno machine squeue answers a case's liveness")
    scratch = Path(tempfile.mkdtemp(prefix="compare-liveness-"))
    try:
        poison = Path(scratch) / "poison"
        marker = _poisoned_path(poison)
        previous = os.environ.get("ORCAMON_COMPARE_SYSTEM_PATH")
        os.environ["ORCAMON_COMPARE_SYSTEM_PATH"] = f"{poison}:/usr/bin:/bin"
        try:
            template = compare_trees.build_fixtures(scratch / "fixtures")
            standins = compare_trees.build_standins(scratch / "bin")
        finally:
            if previous is None:
                os.environ.pop("ORCAMON_COMPARE_SYSTEM_PATH", None)
            else:
                os.environ["ORCAMON_COMPARE_SYSTEM_PATH"] = previous
        case = next(case for case in _cases_for(["ls"]) if case.label == "ls:json")
        outcome = compare_trees.run_case(case, Path(CHECKOUT), template, scratch / "w",
                                         standins, None, None)
        sources = {job.get("liveness_source")
                   for job in json.loads(outcome.stdout)["jobs"]}
        check("liveness is the process table", sources == {"process"}, sources)
        check("no poisoned scheduler ran", not marker.exists(),
              marker.read_text() if marker.exists() else "")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _warm_scenario(label):
    return next(scenario for scenario in compare_trees.scenarios()
                if any(step.case.label == label for step in scenario.steps))


def _case_blocks(output):
    return set(re.findall(r"^case: (.*)$", output, re.MULTILINE))


BO_FIRST_ORDERS = {
    "source": "Mayer", "point": "cycle 1",
    "weak": [{"atoms": [0, 2], "order": 0.0}],
    "partial": [{"atoms": [1, 2], "order": 0.3}],
}


def _bond_orders(document):
    """The Mayers a `connectivity --json` document reports: the source, the
    point and each disagreement's atoms and order, without the elements and
    distances the command also prints."""
    orders = document.get("bond_orders") or {}
    return {
        "source": orders.get("source"),
        "point": orders.get("point"),
        "weak": [{"atoms": item.get("atoms"), "order": item.get("order")}
                 for item in orders.get("weak") or []],
        "partial": [{"atoms": item.get("atoms"), "order": item.get("order")}
                    for item in orders.get("partial") or []],
    }


def test_compare_trees_warm_reads_detect_lost_first_geometry_orders():
    print("\na cached read keeps the first geometry's Mayer orders, and "
          "losing the relink is reported on the warm read alone")
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        template = compare_trees.build_fixtures(scratch / "fixtures")
        standins = compare_trees.build_standins(scratch / "bin")
        scenario = _warm_scenario("connectivity[bo_first]:json:warm")
        outcomes = compare_trees.run_scenario(
            scenario, Path(CHECKOUT), template, scratch / "warm", standins)
        orders = [_bond_orders(json.loads(outcome.stdout))
                  for outcome in outcomes if outcome.code == 0]
        check("the cold and warm reads both report the first geometry's orders",
              len(orders) == 2 and orders == [BO_FIRST_ORDERS, BO_FIRST_ORDERS],
              [(outcome.code, outcome.stdout[:300]) for outcome in outcomes])

        refused = []
        for index, other in enumerate(
                scenario for scenario in compare_trees.scenarios()
                if scenario.name.startswith("warm:")):
            found = compare_trees.run_scenario(
                other, Path(CHECKOUT), template, scratch / f"warm-{index}",
                standins)
            refused += [(step.case.label, outcome.code)
                        for step, outcome in zip(other.steps, found)
                        if outcome.code == 2]
        check("no warm-read scenario is an exit-2 refusal", not refused,
              refused[:6])

        old = _copy_src(scratch, "old")
        new = _copy_src(scratch, "new", [(
            "src/orcamon/core/cache.py",
            "    _relink(state, parser._start_point)\n", "")])
        code, out, err = _tool(None, str(old), str(new), "--only", "connectivity")
        blocks = _case_blocks(out)
        check("the run exits 1", code == 1, (out + err)[-1200:])
        check("the cold reads are equal",
              not ({"connectivity[bo_first]:cold",
                    "connectivity[bo_first]:json:cold"} & blocks), sorted(blocks))
        check("both warm reads differ",
              {"connectivity[bo_first]:warm",
               "connectivity[bo_first]:json:warm"} <= blocks, sorted(blocks))


RESUME_CRITERIA = {
    "dE": {"value": -0.0000038757, "tol": 0.000005, "ok": False},
    "RMS grad": {"value": 0.00045, "tol": 0.0001, "ok": False},
    "MAX grad": {"value": 0.0025, "tol": 0.0003, "ok": False},
    "RMS step": {"value": 0.0020825435, "tol": 0.002, "ok": False},
    "MAX step": {"value": 0.0192646101, "tol": 0.004, "ok": True},
}


def test_compare_trees_resumed_reads_detect_lost_pending_convergence():
    print("\nall three cuts resume a parse, and losing the pending step is "
          "reported on the resumed read alone")
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        template = compare_trees.build_fixtures(scratch / "fixtures")
        standins = compare_trees.build_standins(scratch / "bin")
        resumed = [scenario for scenario in compare_trees.scenarios({"conv"})
                   if scenario.name.startswith("resume:")]
        runs = {}
        for index, scenario in enumerate(resumed):
            runs[scenario.name] = compare_trees.run_scenario(
                scenario, Path(CHECKOUT), template, scratch / f"resume-{index}",
                standins)
        check("every cut's resumed read answers",
              all(found[1].stdout for found in runs.values()),
              {name: found[1].code for name, found in runs.items()})
        check("the before_max_gradient resumed read completes",
              runs["resume:before_max_gradient"][1].code == 0
              and runs["resume:before_max_gradient:json"][1].code == 0,
              {name: found[1].code for name, found in runs.items()
               if "before_max_gradient" in name})
        document = json.loads(runs["resume:before_max_gradient:json"][1].stdout)
        criteria = (document.get("cycles") or [{}])[0].get("criteria")
        check("the resumed cycle-1 criteria are the synthetic values",
              criteria == RESUME_CRITERIA, criteria)

        old = _copy_src(scratch, "old")
        new = _copy_src(scratch, "new", [CACHE_PENDING_EDIT])
        code, out, err = _tool(None, str(old), str(new), "--only", "conv")
        blocks = _case_blocks(out)
        check("the run exits 1", code == 1, (out + err)[-1200:])
        check("the before_max_gradient prefixes are equal",
              not ({"conv[resume_before_max_gradient]:prefix",
                    "conv[resume_before_max_gradient]:json:prefix"} & blocks),
              sorted(blocks))
        check("both resumed reads differ",
              {"conv[resume_before_max_gradient]:resumed",
               "conv[resume_before_max_gradient]:json:resumed"} <= blocks,
              sorted(blocks))


def _scenario_named(name):
    return next(scenario for scenario in compare_trees.scenarios()
                if scenario.name == name)


KEPT_BEFORE = ("    return every_kept(document, as_plan(plan), tree, "
               "sets=sets, poses=poses)")
KEPT_AFTER = ("    return exrecords.kept_for(tree, document, None, "
              "sets=sets, poses=poses)")


def test_compare_trees_replanned_status_detects_hidden_saddles():
    print("\na lower ceiling's replan keeps a dropped scan's saddle in the "
          "status, and hiding it is reported on the post-replan reads")
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        template = compare_trees.build_fixtures(scratch / "fixtures")
        standins = compare_trees.build_standins(scratch / "bin")

        def run(folder, high_rank, shared):
            scenario = _scenario_named(f"replan:{folder}")
            outcomes = compare_trees.run_scenario(
                scenario, Path(CHECKOUT), template, scratch / f"run-{folder}",
                standins)
            fixture = scratch / f"run-{folder}" / "tree" / folder
            plan = json.loads((fixture / "plan.json").read_text())
            saddle = next((fixture / "scans").glob("*/saddle.json")).parent.name
            return (plan, saddle, json.loads(outcomes[3].stdout),
                    outcomes[2].stdout)

        shared_plan, shared_saddle, shared_status, shared_text = run(
            "replan_shared", 1, True)
        dropped_plan, dropped_saddle, dropped_status, dropped_text = run(
            "replan_dropped", 2, False)
        shared_bonds = [tuple(tuple(pair) for pair in scan["bonds"])
                        for scan in shared_plan["scans"]]
        check("the shared replan keeps only the merged shared scan and "
              "Candidate 2's scans",
              ((0, 5),) in shared_bonds and ((1, 6),) not in shared_bonds
              and ((0, 5), (1, 6)) not in shared_bonds
              and any(scan["answer"] == 2 for scan in shared_plan["scans"]),
              shared_bonds)
        check("the dropped replan keeps only Candidate 1's scans",
              bool(dropped_plan["scans"])
              and all(scan["answer"] == 1 for scan in dropped_plan["scans"]),
              [(scan["bonds"], scan["answer"]) for scan in dropped_plan["scans"]])
        for name, status, text, saddle in (
                ("replan_shared", shared_status, shared_text, shared_saddle),
                ("replan_dropped", dropped_status, dropped_text, dropped_saddle)):
            check(f"{name}: the status keeps the historical saddle",
                  status.get("ts") == 1
                  and (status.get("funnel") or {}).get("saddles") == 1
                  and len(status.get("saddles") or []) == 1,
                  f"{status.get('ts')} {status.get('funnel')} "
                  f"{status.get('saddles')}")
            check(f"{name}: its text names the recorded scan",
                  saddle in text, f"{saddle} {text[:400]}")
        check("the shared saddle's folder is the shared scan's",
              shared_saddle == "p1-0-5", shared_saddle)

        old = _copy_src(scratch, "old")
        new = _copy_src(scratch, "new", [(
            "src/orcamon/core/explore_status.py", KEPT_BEFORE, KEPT_AFTER)])
        code, out, err = _tool(None, str(old), str(new), "--only", "explore")
        blocks = _case_blocks(out)
        check("the run exits 1", code == 1, (out + err)[-1200:])
        check("the plan and replan steps are equal",
              not ({"explore[replan_shared]:plan-1500",
                    "explore[replan_shared]:replan-250",
                    "explore[replan_dropped]:plan-1500",
                    "explore[replan_dropped]:replan-250"} & blocks),
              sorted(blocks))
        check("every post-replan status read differs",
              {"explore[replan_shared]:status",
               "explore[replan_shared]:status:json",
               "explore[replan_dropped]:status",
               "explore[replan_dropped]:status:json"} <= blocks,
              sorted(blocks))


def test_compare_trees_mapped_status_detects_stale_nested_attempts():
    print("\na mapped Candidate the screen drops reads no pending Nested "
          "attempt, and losing that filter is reported")
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        template = compare_trees.build_fixtures(scratch / "fixtures")
        standins = compare_trees.build_standins(scratch / "bin")
        stages = {}
        for variant in ("unstable", "open-shell", "stable"):
            scenario = _scenario_named(f"mapped:{variant}")
            outcomes = compare_trees.run_scenario(
                scenario, Path(CHECKOUT), template,
                scratch / f"run-{variant}", standins)
            stages[variant] = json.loads(outcomes[2].stdout)["candidates"][0]["stage"]
        check("the screen's two refusals read scans waiting and the kept one "
              "reads nested scan waiting",
              stages == {"unstable": "scans waiting",
                         "open-shell": "scans waiting",
                         "stable": "nested scan waiting"}, stages)

        old = _copy_src(scratch, "old")
        new = _copy_src(scratch, "new", [(
            "src/orcamon/core/explore_records.py",
            "by_screen=one_consent(document))", "by_screen=False)")])
        code, out, err = _tool(None, str(old), str(new), "--only", "explore")
        blocks = _case_blocks(out)
        check("the run exits 1", code == 1, (out + err)[-1200:])
        check("both excluded cases differ on both reads",
              {"explore[mapped_unstable]:status",
               "explore[mapped_unstable]:status:json",
               "explore[mapped_open_shell]:status",
               "explore[mapped_open_shell]:status:json"} <= blocks,
              sorted(blocks))
        check("the stable positive control stays equal",
              not ({"explore[mapped_stable]:status",
                    "explore[mapped_stable]:status:json"} & blocks),
              sorted(blocks))


CACHE_RELINK_EDIT = (
    "src/orcamon/core/cache.py",
    "    _relink(state, parser._start_point)\n", "")
CACHE_PENDING_EDIT = (
    "src/orcamon/core/cache.py",
    "    _restore_parser_fields(parser, saved)\n",
    "    _restore_parser_fields(parser, saved)\n"
    "    parser._pending_step = None\n")


def _checkout_with(scratch, name, edits):
    return _copy_checkout(scratch, name, edits)


def test_compare_trees_stateful_execution_preserves_each_step():
    print("\nevery piece of the stateful runner is needed: each omission "
          "misses the difference it exists to show")
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        old = _copy_src(scratch, "old")
        warm_new = _copy_src(scratch, "warm-new", [CACHE_RELINK_EDIT])
        resume_new = _copy_src(scratch, "resume-new", [CACHE_PENDING_EDIT])
        kept_new = _copy_src(scratch, "kept-new", [(
            "src/orcamon/core/explore_status.py", KEPT_BEFORE, KEPT_AFTER)])
        mapped_new = _copy_src(scratch, "mapped-new", [(
            "src/orcamon/core/explore_records.py",
            "by_screen=one_consent(document))", "by_screen=False)")])

        resetting = _checkout_with(scratch, "resetting", [(
            "tests/compare_trees.py",
            "    for step in scenario.steps:\n",
            "    for step in scenario.steps:\n"
            "        fixture = _prepare_work(work, template)\n")])
        code, out, err = _tool(resetting, str(old), str(warm_new),
                               "--only", "connectivity")
        _, listed, _ = _tool(resetting, "--list", "--only", "connectivity")
        listed_cases = [line for line in listed.splitlines()
                        if not line.startswith("note")]
        check("resetting between steps misses the warm-connectivity loss",
              code == 0
              and _compare_summary(out) == (len(listed_cases), 0),
              (out + err)[-1200:])

        noappend = _checkout_with(scratch, "noappend", [(
            "tests/compare_trees.py",
            "        handle.write(text[cut:])", "        return")])
        code, out, err = _tool(noappend, str(old), str(resume_new),
                               "--only", "conv")
        _, listed, _ = _tool(noappend, "--list", "--only", "conv")
        listed_cases = [line for line in listed.splitlines()
                        if not line.startswith("note")]
        check("omitting the append misses the resumed-convergence loss",
              code == 0
              and _compare_summary(out) == (len(listed_cases), 0),
              (out + err)[-1200:])

        noreplan = _checkout_with(scratch, "noreplan", [(
            "tests/compare_trees.py",
            "    steps = [*_replan_plan_steps(folder, high_rank, shared)]",
            "    steps = [_replan_plan_steps(folder, high_rank, shared)[0]]")])
        code, out, err = _tool(noreplan, str(old), str(kept_new),
                               "--only", "explore")
        _, listed, _ = _tool(noreplan, "--list", "--only", "explore")
        listed_cases = [line for line in listed.splitlines()
                        if not line.startswith("note")]
        check("omitting the replan misses the hidden saddle",
              code == 0
              and _compare_summary(out) == (len(listed_cases), 0),
              (out + err)[-1200:])

        nostatus = _checkout_with(scratch, "nostatus", [(
            "tests/compare_trees.py",
            "    steps.extend(_replan_status_steps(folder))", "    pass")])
        code, out, err = _tool(nostatus, str(old), str(kept_new),
                               "--only", "explore")
        _, listed, _ = _tool(nostatus, "--list", "--only", "explore")
        listed_cases = [line for line in listed.splitlines()
                        if not line.startswith("note")]
        check("omitting the post-plan status misses the hidden saddle",
              code == 0
              and _compare_summary(out) == (len(listed_cases), 0),
              (out + err)[-1200:])

        nomapped = _checkout_with(scratch, "nomapped", [(
            "tests/compare_trees.py",
            'MAPPED_VARIANTS = ("unstable", "open-shell", "stable")',
            "MAPPED_VARIANTS = ()")])
        code, out, err = _tool(nomapped, str(old), str(mapped_new),
                               "--only", "explore")
        _, listed, _ = _tool(nomapped, "--list", "--only", "explore")
        listed_cases = [line for line in listed.splitlines()
                        if not line.startswith("note")]
        check("omitting the mapped scenarios misses the stale Nested attempt",
              code == 0
              and _compare_summary(out) == (len(listed_cases), 0),
              (out + err)[-1200:])

        planted = _copy_src(scratch, "planted", [(
            "src/orcamon/cli/commands/conv.py",
            "def _render(answer: ConvAnswer) -> Result:\n"
            "    return Result(doc=answer.document, lines=answer.lines, "
            "code=answer.code)\n",
            "def _render(answer: ConvAnswer) -> Result:\n"
            "    if (answer.document.get(\"job\") == "
            "\"resume_before_max_gradient\"\n"
            "            and not answer.document.get(\"cycles\")):\n"
            "        return Result(doc=answer.document,\n"
            "                      lines=[*answer.lines, "
            "\"PLANTED no convergence data\"],\n"
            "                      code=answer.code)\n"
            "    return Result(doc=answer.document, lines=answer.lines, "
            "code=answer.code)\n")])
        code, out, err = _tool(None, str(old), str(planted), "--only", "conv")
        blocks = _case_blocks(out)
        check("the unmutated tool reports the first-step-only difference",
              code == 1
              and "conv[resume_before_max_gradient]:prefix" in blocks,
              (out + err)[-1200:])
        last_only = _checkout_with(scratch, "last-only", [(
            "tests/compare_trees.py",
            "        return [(step.case, before, after) for step, before, after\n"
            "                in zip(payload.steps, old, new)]",
            "        return [(payload.steps[-1].case, old[-1], new[-1])]")])
        code, out, err = _tool(last_only, str(old), str(planted),
                               "--only", "conv")
        check("comparing only the last step misses it",
              code == 0
              and "conv[resume_before_max_gradient]:prefix" not in _case_blocks(out),
              (out + err)[-1200:])

        unsupported = _checkout_with(scratch, "unsupported", [(
            "tests/support/fixtures.py",
            '    scans = plan.get("scans") if isinstance(plan, dict) else None',
            "    scans = None")])
        code, out, err = _tool(unsupported, str(CHECKOUT), "--only", "explore")
        check("a setup failure is an explicit failing scenario, never a skip",
              code == 1 and "stream: setup" in out
              and (_compare_summary(out)[1] or 0) > 0,
              (out + err)[-1600:])


def test_compare_trees_scenarios_are_isolated():
    print("\nsame-tree scenarios run at one and two workers with no leakage, "
          "and a missing reset is caught")
    selected = ["--only", "connectivity", "--only", "conv", "--only", "explore"]
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        listed_code, listed, listed_err = _tool(None, "--list", *selected)
        listed_cases = [line for line in listed.splitlines()
                        if not line.startswith("note")]
        check("--list exits 0", listed_code == 0, listed_err[-500:])
        for jobs in ("1", "2"):
            code, out, err = _tool(None, str(CHECKOUT), str(CHECKOUT),
                                   *selected, "--jobs", jobs)
            invocations, differences = _compare_summary(out)
            check(f"--jobs {jobs} reports no difference",
                  code == 0 and differences == 0, (out + err)[-1200:])
            check(f"--jobs {jobs} counts every listed invocation",
                  invocations == len(listed_cases),
                  f"{invocations} invocations, {len(listed_cases)} listed")

        resetless = _copy_checkout(scratch, "resetless", [(
            "tests/compare_trees.py",
            "        new = run_scenario(payload, self.new_tree, self.template, work,\n"
            "                           self.standins, self.helper_pid, self.chosen,\n"
            "                           reset=True)",
            "        new = run_scenario(payload, self.new_tree, self.template, work,\n"
            "                           self.standins, self.helper_pid, self.chosen,\n"
            "                           reset=False)")])
        code, out, err = _tool(resetless, str(CHECKOUT), "--only", "conv")
        check("a missing reset is caught as a false prefix difference",
              code == 1
              and "conv[resume_before_max_gradient]:prefix" in _case_blocks(out),
              (out + err)[-1600:])


BLACK_BOX_TESTS = []

SLOW_TESTS = ["test_compare_trees_warm_reads_detect_lost_first_geometry_orders"]

TESTS = [
    "test_compare_trees_every_command_has_a_matrix_entry",
    "test_compare_trees_a_tree_compared_with_itself_shows_no_difference",
    "test_compare_trees_a_planted_difference_is_reported",
    "test_compare_trees_a_git_ref_resolves",
    "test_compare_trees_only_and_list",
    "test_compare_trees_a_changed_write_is_reported_as_a_file_difference",
    "test_compare_trees_a_changed_remote_refusal_is_reported",
    "test_compare_trees_the_stand_in_tui_is_compared",
    "test_compare_trees_list_shows_remote_tui_and_writer_cases",
    "test_compare_trees_a_timed_out_case_is_a_difference",
    "test_compare_trees_list_with_two_only_names",
    "test_compare_trees_a_missing_job_refusal_is_compared",
    "test_compare_trees_liveness_reads_the_process_table",
    "test_compare_trees_warm_reads_detect_lost_first_geometry_orders",
    "test_compare_trees_resumed_reads_detect_lost_pending_convergence",
    "test_compare_trees_replanned_status_detects_hidden_saddles",
    "test_compare_trees_mapped_status_detects_stale_nested_attempts",
    "test_compare_trees_stateful_execution_preserves_each_step",
    "test_compare_trees_scenarios_are_isolated",
]


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
