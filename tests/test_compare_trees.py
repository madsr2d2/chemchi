"""The checked-in tree comparer: its matrix, its output and its exit status,
tested through the tool itself, as the suites run commands.

    python tests/test_compare_trees.py
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (  # noqa: E402
    CHECKOUT,
    FAILURES,
    check,
    child_environment,
    run_script,
)

import compare_trees  # noqa: E402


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


def _summary(output):
    lines = [line for line in output.strip().splitlines() if line.strip()]
    match = re.fullmatch(r"(\d+) invocation\(s\), (\d+) difference\(s\)", lines[-1] if lines else "")
    return (int(match.group(1)), int(match.group(2))) if match else (None, None)


def _listed(checkout=None):
    code, out, err = _tool(checkout, "--list")
    return code, out.splitlines(), err


def _poisoned_path(directory):
    """Four programs a real run must never reach; each writes its marker."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / "ran"
    for program in ("orca", "xtb", "crest", "ssh"):
        script = directory / program
        script.write_text(f"#!/bin/sh\necho {program} >> {marker}\nexit 1\n")
        script.chmod(0o755)
    return marker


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
        code, out, err = _tool(None, str(CHECKOUT), env=env)
        invocations, differences = _summary(out)
        listed_code, listed, _ = _listed()
        check("the run exits 0", code == 0, err[-800:])
        check("no invocation differs", differences == 0, out[-2000:])
        check("the summary counts the whole matrix",
              invocations == len(listed) and invocations >= 4 * len(COMMAND_NAMES),
              f"{invocations} invocations, {len(listed)} listed, "
              f"{len(COMMAND_NAMES)} commands")
        check("no real orca, xtb, crest or ssh ran", not marker.exists(),
              marker.read_text() if marker.exists() else "")
        check("--list itself exits 0", listed_code == 0)


def test_compare_trees_a_planted_difference_is_reported():
    print("\nfour planted differences, each named with its command")
    edits = [
        ("src/orcamon/cli/commands/show.py",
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
              "case: geom:usage-no-job" in out and "OLD exit: 2" in out
              and "NEW exit: 1" in out, out[:4000])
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
        show = repo / "src" / "orcamon" / "cli" / "commands" / "show.py"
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
    invocations, differences = _summary(out)
    check("--only show runs only show's cases",
          code == 0 and invocations == len(cases) and differences == 0,
          f"{invocations} of {len(cases)}; {err[-500:]}")

    with tempfile.TemporaryDirectory() as tmp:
        old = _copy_src(tmp, "old")
        new = _copy_src(tmp, "new", [(
            "src/orcamon/cli/commands/show.py",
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


SLOW_TESTS = []

TESTS = [
    "test_compare_trees_every_command_has_a_matrix_entry",
    "test_compare_trees_a_tree_compared_with_itself_shows_no_difference",
    "test_compare_trees_a_planted_difference_is_reported",
    "test_compare_trees_a_git_ref_resolves",
    "test_compare_trees_only_and_list",
]


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
