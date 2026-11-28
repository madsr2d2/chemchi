"""Compare two trees of chemchi, command by command.

    .venv/bin/python tests/compare_trees.py OLD [NEW]
    .venv/bin/python tests/compare_trees.py --list

OLD and NEW are directories holding a checkout (each has `src/chemchi`) or a
git ref of the checkout that holds this tool; NEW defaults to that checkout's
working tree. Both trees are given the same synthetic job trees, the same
paths and the same minimal environment, and each tree imports its own `src`;
only the invocations whose standard output, standard error, exit status or
written files differ are printed, in one block each. The last line is always
`N invocation(s), M difference(s)`, and the exit status is 0 when M is 0, 1
when anything differs and 2 on a usage error.

The matrix is the data table `MATRIX` below, keyed by command name. A command's
text and `--json` cases, its `--help`, its usage errors and its `--max-lines`
edges are generated from that entry and the parser, and every command also
runs once on a `fakehost:` remote root. Writers have their job root's files
compared after each invocation. `view` runs against a stand-in live TUI; it is
the only command whose case needs one.

Some work is stateful, and is not one invocation. `Scenario` below is an
ordered sequence of invocations on one tree, each prepared by its own step
hook: a cold read followed by a warm one over the same cache, a parse resumed
from an appended log, a plan re-run at a lower ceiling and the status after it,
each tree run from a cold start. A scenario runs as one unit beside the
single-invocation matrix cases; every step is compared, and a failed setup is
reported as a difference, never skipped.

Nothing here starts ORCA, xtb or CREST and nothing reads a real job: `PATH` is
the stand-ins and the machine's programs less the schedulers, MPI, ssh and
the job programs (`SYSTEM_DENIED`), every binary variable points at a stand-in,
and every invocation works under its own scratch cache, state, config, temp
and home directories.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import difflib
import io
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHECKOUT = HERE.parent
# This tool's own tree answers for its fixtures and its command list, and it
# must win over an installed copy of chemchi.
sys.path.insert(0, str(CHECKOUT / "src"))
sys.path.insert(0, str(HERE))

from chemchi.cli import build_parser, subcommands
from chemchi.cli.commands import COMMANDS
from support.fixtures import (
    BRIDGE,
    DIOL_XYZ,
    SELECT_ATOMS,
    _OPT_FREQ,
    _atoms_job,
    _barrier_jobs,
    _displace_job,
    _fake_orca,
    _fake_program,
    _fake_ssh,
    _runs_tree,
    _select_jobs,
    _tree,
    _water_job,
    bench_opt,
    bench_ts,
    docker_job,
    first_geometry_orders_job,
    install_recorded_saddle,
    irc_tree,
    multilayer_job,
    neb_tree,
    passive_mapped_folder,
    old_reaction_folder,
    passive_replan_folder,
    resume_cut_patterns,
    route_xtb,
)

# One invocation may not take longer than this; a case that does is reported as
# a difference, never waited on. Named so a test can lower it by copying the
# tool with a smaller number.
INVOCATION_TIMEOUT_S = 120.0

# In a case's arguments, this stands for the fixture tree's path, which is
# known only when the case runs: an `explore --plan` names the route stand-in
# xtb the scenario's fixture holds beside its folders.
FIXTURE_TOKEN = "@FIXTURE@"
ROUTE_XTB_ARGS = ("--xtb", f"{FIXTURE_TOKEN}/route-scan-xtb")

# The command line marker of the stand-in TUI process. A test scans the process
# table for it to prove that no helper outlives a run.
TUI_HELPER_TOKEN = "compare_trees stand-in TUI"

# The default worker count: the smaller of 8 and the machine's CPU count.
MAX_JOBS = 8


@dataclass(frozen=True)
class Entry:
    """One command's place in the matrix.

    `args` are complete argument lists (without the command name and without
    the JOB when `jobs` is given); `jobs` are the fixture jobs the command runs
    on, appended after the flags unless `job_first` puts the JOB before them. `writer` means the job root's files
    are compared after every case. `note` says why a case cannot run here,
    when one cannot.
    """

    args: tuple[tuple[str, ...], ...] = ((),)
    jobs: tuple[str, ...] = ()
    writer: bool = False
    job_first: bool = False
    note: str = ""
    # Complete argument lists naming a job that does not exist, for a command
    # whose jobs are positionals it does not declare as `takes_job`, so its
    # missing-job refusal is compared too.
    missing: tuple[tuple[str, ...], ...] = ()


# The data table the spec asks for. Keys must equal the names in COMMANDS;
# `tests/test_compare_trees.py` fails when they do not.
MATRIX: dict[str, Entry] = {
    "tui": Entry(note="interactive: covered by its --help and its usage errors"),
    "ls": Entry(),
    "show": Entry(jobs=("opt_done", "ts/final", "broken", "not_yet")),
    "files": Entry(jobs=("opt_done", "ts/final")),
    "conv": Entry(jobs=("opt_done", "scan_done")),
    "energies": Entry(jobs=("opt_done", "scan_done", "docker")),
    "barrier": Entry(args=(("sp_ts", "sp_rc", "sp_pc"),),
                     missing=(("sp_ts", "sp_rc", "no-such-job"),)),
    "geom": Entry(jobs=("opt_done", "scan_done")),
    "measure": Entry(args=(("0", "1"), ("0", "1", "2")), jobs=("opt_done",),
                     job_first=True),
    "compare": Entry(args=(("opt_done", "ts/final"), ("opt_done", "broken")),
                     missing=(("opt_done", "no-such-job"), ("no-such-job", "opt_done"))),
    "select": Entry(args=(("--atoms", "0", "--molecule"),), jobs=("sel",)),
    "edit": Entry(args=(("--cycle", "1", "--set-distance", "0", "1", "1.1",
                         "-o", "edited.xyz"),),
                  jobs=("water",), writer=True),
    "derive": Entry(args=(("--draft", "derived", "--keywords", "! B97-3c Opt",
                           "--no-focus"),),
                    jobs=("opt_done",), writer=True),
    "dock": Entry(args=(("water", "water", "--draft", "docked"),), writer=True,
                  missing=(("water", "no-such-job", "--draft", "docked"),)),
    "new": Entry(args=(("--smiles", "O", "--draft", "newjob", "--no-focus"),),
                 writer=True),
    "build": Entry(args=(("diol", "--at", "1", "7", "--fragment", BRIDGE,
                          "--draft", "bridged", "--no-focus"),), writer=True),
    "displace": Entry(args=(("--mode", "6", "--direction", "+",
                             "--amplitude", "0.1", "-o", "displaced.xyz"),),
                      jobs=("modes_all",), writer=True),
    "check": Entry(jobs=("opt_done", "ts/final", "scan_done")),
    "connectivity": Entry(jobs=("opt_done", "ts/final", "bo_first")),
    "describe": Entry(jobs=("water", "sel")),
    "propose": Entry(args=(("water", "water", "--enumerate", "--out", "set.json"),),
                     writer=True,
                     missing=(("water", "no-such-job", "--enumerate", "--out", "set.json"),)),
    "pot": Entry(args=(("init", "pot_dir"),), writer=True),
    "explore": Entry(args=(("reaction", "--status"),)),
    "campaign": Entry(args=(("init", "camp"),), writer=True),
    "changes": Entry(args=(("opt_done", "ts/final"),
                           ("opt_done", "ts/final", "--against", "missing.json")),
                     missing=(("opt_done", "no-such-job"),)),
    "run": Entry(args=(("--dry-run",),), jobs=("notyet",),
                 note="dry-run only: a real start is the stand-in's own suites"),
    "stop": Entry(jobs=("opt_done",)),
    "clean": Entry(args=(("--scratch", "--yes"),), jobs=("scratchjob",),
                   writer=True),
    "connect": Entry(args=(("--check", "fakehost"),)),
    "view": Entry(note="against the stand-in live TUI; a refusal is its remote case"),
    "focus": Entry(jobs=("opt_done",),
                   note="its refusals: the stand-in never takes a focus request"),
    "snapshot": Entry(args=(("-o", "snap.txt"),), jobs=("opt_done",), writer=True),
    "freqs": Entry(args=((), ("--mode", "6")), jobs=("modes_all",)),
    "input": Entry(jobs=("opt_done", "runs/crest_done")),
    "notes": Entry(jobs=("opt_done", "noted")),
    "errors": Entry(jobs=("broken", "opt_done")),
    "tail": Entry(args=((), ("-n", "3"), ("--grep", "FINAL")), jobs=("opt_done",)),
    "wait": Entry(args=(("--until", "done", "--timeout", "0"),), jobs=("opt_done",)),
    "skill": Entry(),
}

# A helper run under each tree's interpreter and PYTHONPATH. It walks the
# parser and prints every action as JSON, so a changed flag shows up even when
# its help text did not change.
PARSER_HELPER = r'''
import json
import sys
from chemchi.cli import build_parser, subcommands

def plain(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return repr(value)

def action(item):
    return {name: plain(getattr(item, name)) for name in
            ("option_strings", "dest", "nargs", "choices", "default",
             "required", "metavar", "help")}

wanted = sys.argv[1:]
parser = build_parser()
document = {"top": [action(item) for item in parser._actions]}
commands = {}
for name, sub in subcommands(parser).items():
    if not wanted or name in wanted:
        commands[name] = [action(item) for item in sub._actions]
document["commands"] = commands
print(json.dumps(document, sort_keys=True))
'''


@dataclass(frozen=True)
class Case:
    """One invocation, in the matrix or as a scenario step."""

    label: str
    command: str
    args: tuple[str, ...]
    remote: bool = False
    parser: bool = False
    writer: bool = False
    scenario: bool = False

    def display(self, root: str = "<ROOT>") -> str:
        if self.parser:
            scope = f" ({self.command})" if self.command else ""
            return f"parser actions{scope}"
        where = f"fakehost:{root}" if self.remote else root
        line = shlex.join(["--root", where, *self.args])
        return f"{line} [{self.label}]" if self.scenario else line


@dataclass(frozen=True)
class ScenarioStep:
    """One invocation of a stateful scenario, and the setup before it."""

    case: Case
    before: Callable[[Path], None] | None = None


@dataclass(frozen=True)
class Scenario:
    """An ordered sequence of invocations over one tree, run as one unit.

    Every tree starts cold: `run_scenario` prepares the work folder once and
    runs the steps in order without resetting it, so a later step sees what an
    earlier one left in the cache, the job tree or the folder.
    """

    command: str
    name: str
    steps: tuple[ScenarioStep, ...]


def _has_option(name: str, option: str, parsers: dict) -> bool:
    return any(option in action.option_strings for action in parsers[name]._actions)


def _takes_job(name: str) -> bool:
    return next(command for command in COMMANDS if command.name == name).takes_job


def _has_required_positional(name: str, parsers: dict) -> bool:
    return any(not action.option_strings and action.dest != "help"
               and action.nargs in (None, "+", "*")
               for action in parsers[name]._actions)


def _matrix_case_label(name: str, job: str, variant: tuple[str, ...],
                       multiple: bool) -> str:
    """A case's stable name: the command, its job, and -- when the entry has
    more than one argument list -- the variant's own words, so no two cases
    in the matrix share a label."""
    parts = []
    if job:
        parts.append(job)
    if multiple and variant:
        parts.extend(variant)
    return f"{name}[{' '.join(parts)}]" if parts else name


def _matrix_cases(selected: set[str] | None = None) -> list[Case]:  # noqa: C901, PLR0912
    """The single-invocation matrix cases, in command order, then the
    top-level help and the parser comparison. `selected` restricts it to
    those commands. Scenario steps are added by `matrix_cases`."""
    parsers = subcommands(build_parser())
    cases: list[Case] = []
    for name, entry in MATRIX.items():
        if selected is not None and name not in selected:
            continue
        takes_job = _takes_job(name)
        variants = entry.args or ((),)
        multiple = len(variants) > 1
        base_text: Case | None = None
        for variant in variants:
            if entry.jobs:
                for job in entry.jobs:
                    args = (*variant, job) if not entry.job_first else (job, *variant)
                    label = _matrix_case_label(name, job, variant, multiple)
                    text = Case(label, name, (name, *args), writer=entry.writer)
                    cases.append(text)
                    if base_text is None:
                        base_text = text
                    if _has_option(name, "--json", parsers):
                        cases.append(Case(f"{label}:json", name,
                                          (name, *args, "--json"), writer=entry.writer))
            else:
                label = _matrix_case_label(name, "", variant, multiple)
                text = Case(label, name, (name, *variant), writer=entry.writer)
                cases.append(text)
                if base_text is None:
                    base_text = text
                if _has_option(name, "--json", parsers):
                    cases.append(Case(f"{label}:json", name,
                                      (name, *variant, "--json"), writer=entry.writer))
        # The stand-in TUI answers view's text and --json cases; its refusal is
        # the remote case below, where no stand-in view document exists.
        cases.append(Case(f"{name}:help", name, (name, "--help")))
        if takes_job or _has_required_positional(name, parsers):
            cases.append(Case(f"{name}:usage-missing", name, (name,)))
        cases.append(Case(f"{name}:usage-unknown", name, (name, "--no-such-option")))
        cases.append(Case(f"{name}:usage-choice", name,
                          (name, "--liveness", "no-such-choice")))
        if takes_job or entry.jobs:
            cases.append(Case(f"{name}:usage-no-job", name, (name, "no-such-job")))
        for index, missing in enumerate(entry.missing):
            cases.append(Case(f"{name}:usage-no-job[{index}]", name, (name, *missing),
                              writer=entry.writer))
        if _has_option(name, "--max-lines", parsers) and base_text is not None:
            for value in ("0", "1", "2", "10000"):
                cases.append(Case(
                    f"{name}:max-lines={value}", name,
                    (base_text.args[0], "--max-lines", value, *base_text.args[1:]),
                    writer=entry.writer))
        if base_text is not None:
            cases.append(Case(f"{name}:remote", name, base_text.args, remote=True,
                              writer=entry.writer))
    if selected is None:
        cases.append(Case("help:top", "", ("--help",)))
        parser_scope = ""
    else:
        parser_scope = ",".join(sorted(selected))
    cases.append(Case(f"parser[{parser_scope}]" if parser_scope else "parser",
                      parser_scope, ("parser",), parser=True))
    return cases


def matrix_cases(selected: set[str] | None = None) -> list[Case]:
    """Every invocation the tool runs: the single-invocation matrix cases and
    every stateful scenario's steps."""
    base = _matrix_cases(selected)
    scenarios_found = scenarios(selected, base)
    return [*base, *(step.case for scenario in scenarios_found
                     for step in scenario.steps)]


# --- stateful scenarios ------------------------------------------------------

# The commands whose successful cases are read once cold and once warm. This
# is an explicit list, not `writer or not`: a writer does work, an action does
# something else, and a read that refuses is not a successful read.
READ_COMMANDS = (
    "ls", "show", "files", "conv", "energies", "barrier", "geom", "measure",
    "compare", "select", "check", "connectivity", "describe", "changes", "freqs",
    "input", "notes", "errors", "tail", "wait", "skill",
)

# The read variants that exit 2: a refusal is a matrix case, never a warm
# read's cold or warm half.
WARM_REFUSALS = frozenset({
    ("compare", ("opt_done", "broken")),
    ("input", ("runs/crest_done",)),
    ("changes", ("opt_done", "ts/final", "--against", "missing.json")),
})

# Scenario 1's kind, in one place: which matrix cases are read cold then warm.
def _is_warm_read(case: Case) -> bool:
    if case.command not in READ_COMMANDS or case.remote or case.parser:
        return False
    if case.label.endswith(":json"):
        return False
    if any(part in case.label for part in (":help", ":usage-", ":max-lines=")):
        return False
    return (case.command, tuple(case.args[1:])) not in WARM_REFUSALS


def _warm_read_scenarios(base: list[Case], selected: set[str] | None) -> list[Scenario]:
    """Scenario 1: each successful read, cold in one process and warm in the
    next over the same root and cache. Text and `--json` start from their own
    cold read, so neither warms the other."""
    parsers = subcommands(build_parser())
    found: list[Scenario] = []
    for case in base:
        if not _is_warm_read(case):
            continue
        if selected is not None and case.command not in selected:
            continue
        found.append(Scenario(
            case.command, f"warm:{case.label}",
            (ScenarioStep(Case(f"{case.label}:cold", case.command, case.args,
                               scenario=True)),
             ScenarioStep(Case(f"{case.label}:warm", case.command, case.args,
                               scenario=True)))))
        if _has_option(case.command, "--json", parsers):
            args = (*case.args, "--json")
            found.append(Scenario(
                case.command, f"warm:{case.label}:json",
                (ScenarioStep(Case(f"{case.label}:json:cold", case.command, args,
                                   scenario=True)),
                 ScenarioStep(Case(f"{case.label}:json:warm", case.command, args,
                                   scenario=True)))))
    return found


def _write_resume_prefix(fixture: Path, name: str, text: str, cut: int) -> None:
    """The job's first half: its input and the log cut at `cut`. A job that is
    already there is left as it is, so a scenario run without a reset reads
    the completed job its earlier run left (the isolation check plants that
    omission)."""
    job = Path(fixture) / name
    if (job / "job.out").exists():
        return
    job.mkdir(parents=True, exist_ok=True)
    (job / "job.inp").write_text(_OPT_FREQ)
    (job / "job.out").write_text(text[:cut])


def _append_resume_suffix(fixture: Path, name: str, text: str, cut: int) -> None:
    """The job's second half, appended in place between the two reads."""
    path = Path(fixture) / name / "job.out"
    with path.open("a") as handle:
        handle.write(text[cut:])


def _resume_scenarios(selected: set[str] | None) -> list[Scenario]:
    """Scenario 2: a log read at a cut, appended in place, and read again in
    another process -- text and `--json` from their own runs."""
    if selected is not None and "conv" not in selected:
        return []
    found: list[Scenario] = []
    for cut_name, full_text, cut in resume_cut_patterns():
        job = f"resume_{cut_name}"
        prefix = lambda fixture, job=job, text=full_text, cut=cut: (
            _write_resume_prefix(fixture, job, text, cut))
        suffix = lambda fixture, job=job, text=full_text, cut=cut: (
            _append_resume_suffix(fixture, job, text, cut))
        found.append(Scenario(
            "conv", f"resume:{cut_name}",
            (ScenarioStep(Case(f"conv[{job}]:prefix", "conv", ("conv", job),
                               scenario=True), before=prefix),
             ScenarioStep(Case(f"conv[{job}]:resumed", "conv", ("conv", job),
                               scenario=True), before=suffix))))
        found.append(Scenario(
            "conv", f"resume:{cut_name}:json",
            (ScenarioStep(Case(f"conv[{job}]:json:prefix", "conv",
                               ("conv", job, "--json"), scenario=True),
                          before=prefix),
             ScenarioStep(Case(f"conv[{job}]:json:resumed", "conv",
                               ("conv", job, "--json"), scenario=True),
                          before=suffix))))
    return found


def _replan_plan_steps(folder: str, high_rank: int) -> tuple[ScenarioStep, ...]:
    """The ceiling-1500 plan and the recorded saddle plus the ceiling-250
    replan: the two steps that make a dropped Candidate's history visible."""
    plan = ScenarioStep(
        Case(f"explore[{folder}]:plan-1500", "explore",
             ("explore", folder, "--plan", "--cores", "1", *ROUTE_XTB_ARGS),
             writer=True, scenario=True),
        before=lambda fixture, folder=folder, high_rank=high_rank: (
            route_xtb(Path(fixture)),
            passive_replan_folder(fixture, folder, high_rank=high_rank,
                                  ceiling=1500.0)))
    replan = ScenarioStep(
        Case(f"explore[{folder}]:replan-250", "explore",
             ("explore", folder, "--plan", "--ceiling", "250", "--cores", "1",
              *ROUTE_XTB_ARGS),
             writer=True, scenario=True),
        before=lambda fixture, folder=folder: (
            install_recorded_saddle(Path(fixture) / folder)))
    return (plan, replan)


def _replan_status_steps(folder: str) -> tuple[ScenarioStep, ...]:
    return (
        ScenarioStep(Case(f"explore[{folder}]:status", "explore",
                          ("explore", folder, "--status", "--cores", "1"),
                          scenario=True)),
        ScenarioStep(Case(f"explore[{folder}]:status:json", "explore",
                          ("explore", folder, "--status", "--json", "--cores", "1"),
                          scenario=True)),
    )


def _replanned_scenario(folder: str, high_rank: int) -> Scenario:
    """Scenario 3: plan at 1500, record a saddle, replan at 250, then read the
    status that must still show what the dropped scan found."""
    steps = [*_replan_plan_steps(folder, high_rank)]
    steps.extend(_replan_status_steps(folder))
    return Scenario("explore", f"replan:{folder}", tuple(steps))


MAPPED_VARIANTS = ("planned",)


def _mapped_scenario(variant: str) -> Scenario:
    """Scenario 4: a mapped folder's one plan, then its grid status."""
    folder = f"mapped_{variant.replace('-', '_')}"
    return Scenario("explore", f"mapped:{variant}", (
        ScenarioStep(
            Case(f"explore[{folder}]:plan", "explore",
                 ("explore", folder, "--plan", "--cores", "1", *ROUTE_XTB_ARGS),
                 writer=True, scenario=True),
            before=lambda fixture, folder=folder: (
                route_xtb(Path(fixture)), passive_mapped_folder(fixture, folder))),
        ScenarioStep(
            Case(f"explore[{folder}]:status", "explore",
                 ("explore", folder, "--status", "--cores", "1"),
                 scenario=True)),
        ScenarioStep(Case(f"explore[{folder}]:status:json", "explore",
                          ("explore", folder, "--status", "--json", "--cores", "1"),
                          scenario=True)),
    ))


def _old_folder_scenario() -> Scenario:
    """Scenario 5: a folder an older version planned, read by status."""
    folder = "old_folder"
    return Scenario("explore", "old", (
        ScenarioStep(
            Case(f"explore[{folder}]:status", "explore",
                 ("explore", folder, "--status", "--cores", "1"),
                 scenario=True),
            before=lambda fixture, folder=folder: old_reaction_folder(
                fixture, folder)),
        ScenarioStep(Case(f"explore[{folder}]:status:json", "explore",
                          ("explore", folder, "--status", "--json", "--cores", "1"),
                          scenario=True)),
    ))


def _explore_scenarios(selected: set[str] | None) -> list[Scenario]:
    if selected is not None and "explore" not in selected:
        return []
    return [
        _replanned_scenario("replan_dropped", 2),
        *[_mapped_scenario(variant) for variant in MAPPED_VARIANTS],
        *[_old_folder_scenario()],
    ]


def scenarios(selected: set[str] | None = None,
              base: list[Case] | None = None) -> list[Scenario]:
    """Every stateful scenario, in a stable order. `selected` restricts them
    to those whose command is named, as `--only` does for the matrix."""
    if base is None:
        base = _matrix_cases(selected)
    return [*_warm_read_scenarios(base, selected),
            *_resume_scenarios(selected),
            *_explore_scenarios(selected)]


# --- normalisation -----------------------------------------------------------

# One list, each rule naming the output it is for. The same rules run over
# standard output, standard error and the text of a written file.
NORMALISATIONS: list[tuple[str, str]] = [
    # The current time and a job's age, as JSON numbers: `updated_unix_s`,
    # `age_s`, `last_output_age_s`, `requested_unix_s` and `ls --levels`'s
    # `newest_age_s`.
    (r'("(?:updated_unix_s|requested_unix_s|age_s|last_output_age_s|wall_time_s|'
     r'since_unix_s|started_unix_s|newest_age_s)":\s*)[-+0-9.eE]+', r"\1<AGE>"),
    # An ISO timestamp, where a command prints one.
    (r"\b\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?\b", "<TIME>"),
    # An age in text, as `units.format_age` prints it ("<1 min", "7 min",
    # "2.5 h", "3.0 d"), so two runs either side of a rounding boundary match.
    (r"\b(?:<1 min|\d+ min|\d+\.\d h|\d+\.\d d)\b", "<AGE>"),
    # A process id in text ("TUI pid 123", "pid 123") and in JSON
    # (`"pid":123`).
    (r'\bTUI pid \d+\b', "TUI pid <PID>"),
    (r'\bpid \d+\b', "pid <PID>"),
    (r'("pid":\s*)\d+', r"\1<PID>"),
]


def normalise(text: str, scratch: Path) -> str:
    for pattern, replacement in NORMALISATIONS:
        text = re.sub(pattern, replacement, text)
    # The machine's own host name.
    text = text.replace(socket.gethostname(), "<HOST>")
    # Any remaining path under this run's scratch root.
    text = text.replace(str(scratch), "<SCRATCH>")
    return text


# --- fixtures ----------------------------------------------------------------


def build_fixtures(directory: Path) -> Path:
    """The synthetic job trees the suites already build, made once from this
    tool's own checkout. Returns the template root every case is copied from."""
    root = directory / "tree"
    root.mkdir(parents=True)
    _tree(root)
    _runs_tree(root / "runs")
    irc_tree(root / "irc")
    neb_tree(root / "neb")
    multilayer_job(root)
    docker_job(root / "docker")
    _barrier_jobs(root)
    _select_jobs(root)
    _displace_job(root)
    _water_job(root, "water")
    _atoms_job(root, "hex", SELECT_ATOMS)
    first_geometry_orders_job(root)
    bench_opt(root / "bench", "opt", [("O", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0),
                                      ("H", 0.0, 1.0, 0.0)])
    bench_ts(root / "bench", "ts", [("O", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0),
                                    ("H", 0.0, 1.0, 0.0)], imaginary=(-150.0,))
    _job(root, "diol", "! r2SCAN-3c Opt\n* xyzfile 0 1 job.xyz\n", DIOL_XYZ)
    _job(root, "notyet", "! B97-3c Opt\n* xyz 0 1\nO 0 0 0\n*\n")
    _job(root, "noted",
         "# chemchi new: smiles O\n# Note: a fixture note\n# Note: its second line\n"
         "! B97-3c SP\n* xyz 0 1\nO 0 0 0\n*\n")
    scratch = root / "scratchjob"
    scratch.mkdir()
    (scratch / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nO 0 0 0\n*\n")
    for name in ("job.gbw", "job.gbw.tmp", "job_DS1.cosmo", "job.tmp"):
        (scratch / name).write_text("scratch\n")
    return root


def _job(root: Path, name: str, inp: str, xyz: str | None = None) -> Path:
    job = root / name
    job.mkdir(parents=True)
    (job / "job.inp").write_text(inp)
    if xyz is not None:
        (job / "job.xyz").write_text(xyz)
    return job


# Programs a case must never reach on the machine: the job schedulers and MPI
# (a real `squeue` would read the person's queue and steer liveness to SLURM),
# ssh, and ORCA, xtb and CREST themselves.
SYSTEM_DENIED = frozenset({
    "squeue", "sinfo", "scancel", "sbatch", "srun", "salloc", "sacct", "scontrol",
    "mpirun", "mpiexec", "ssh", "orca", "xtb", "crest"})
SYSTEM_DENIED_PREFIXES = ("orca_", "otool_")


def _system_directories() -> list[str]:
    """The machine's program directories a case may use, from
    `CHEMCHI_COMPARE_SYSTEM_PATH` (a test plants a poisoned program there) or
    `/usr/bin:/bin`."""
    value = os.environ.get("CHEMCHI_COMPARE_SYSTEM_PATH") or "/usr/bin:/bin"
    return [part for part in value.split(os.pathsep) if part]


def build_standins(directory: Path) -> Path:
    """The fake orca, xtb, crest and ssh the suites use, and beside them in
    `system/` a link to every machine program except `SYSTEM_DENIED`. `PATH`
    is this directory then `system/`, so no real job program can run and
    liveness reads the process table on every machine."""
    directory.mkdir(parents=True, exist_ok=True)
    _fake_orca(directory)
    _fake_program(directory, "xtb")
    _fake_program(directory, "crest")
    _fake_ssh(directory)
    system = directory / "system"
    system.mkdir(exist_ok=True)
    for source in _system_directories():
        try:
            entries = sorted(os.scandir(source), key=lambda entry: entry.name)
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if (name in SYSTEM_DENIED or name.startswith(SYSTEM_DENIED_PREFIXES)
                    or (system / name).exists() or (system / name).is_symlink()):
                continue
            (system / name).symlink_to(entry.path)
    return directory


# --- trees -------------------------------------------------------------------


class UsageError(Exception):
    """A command-line mistake: exit 2 with one line on standard error."""


def resolve_tree(argument: str, destination: Path) -> Path:
    """A directory holding `src/chemchi` as it is, or a git ref exported with
    `git archive` into `destination` (never a worktree of the person's repo)."""
    candidate = Path(argument).expanduser()
    if (candidate / "src" / "chemchi").is_dir():
        return candidate.resolve()
    resolved = subprocess.run(
        ["git", "-C", str(CHECKOUT), "rev-parse", "--verify", "--quiet",
         f"{argument}^{{commit}}"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if resolved.returncode != 0:
        raise UsageError(f"{argument!r} is not a directory holding src/chemchi "
                         f"and not a git ref of {CHECKOUT}")
    archive = subprocess.run(
        ["git", "-C", str(CHECKOUT), "archive", "--format=tar", argument],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if archive.returncode != 0:
        raise UsageError(f"git archive {argument!r} failed: "
                         f"{archive.stderr.decode(errors='replace').strip()}")
    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
        tar.extractall(destination)
    if not (destination / "src" / "chemchi").is_dir():
        raise UsageError(f"the ref {argument!r} has no src/chemchi")
    return destination


# --- one invocation ----------------------------------------------------------


@dataclass
class Outcome:
    stdout: str = ""
    stderr: str = ""
    code: int = 0
    timed_out: bool = False
    files: dict[str, bytes] | None = None
    setup_failed: bool = False


def _case_environment(tree: Path, work: Path, standins: Path) -> dict[str, str]:
    """The environment a tree's invocation gets: its own `src` first on
    PYTHONPATH, scratch XDG/TMPDIR/HOME, the stand-ins first on PATH, and every
    binary variable pointed at a stand-in."""
    return {
        "PATH": f"{standins}{os.pathsep}{standins / 'system'}",
        "PYTHONPATH": str(tree / "src"),
        "PYTHONIOENCODING": "utf-8",
        "LC_ALL": "C.UTF-8",
        "LANG": "C.UTF-8",
        "TZ": "UTC",
        "PYTHONHASHSEED": "0",
        "HERDR_ENV": "0",
        "CHEMCHI_NO_SKILL_CHECK": "1",
        "COLUMNS": "90",
        "HOME": str(work / "home"),
        "TMPDIR": str(work / "tmp"),
        "XDG_CACHE_HOME": str(work / "cache"),
        "XDG_STATE_HOME": str(work / "state"),
        "XDG_CONFIG_HOME": str(work / "config"),
        "CHEMCHI_SSH": str(standins / "ssh"),
        "CHEMCHI_REMOTE_PYTHON": sys.executable,
        "CHEMCHI_ORCA": str(standins / "orca"),
        "CHEMCHI_XTB": str(standins / "xtb"),
        "CHEMCHI_CREST": str(standins / "crest"),
    }


def _prepare_work(work: Path, template: Path) -> Path:
    """A fresh copy of the fixture tree at the same path for either tree."""
    shutil.rmtree(work, ignore_errors=True)
    for name in ("home", "tmp", "cache", "state", "config"):
        (work / name).mkdir(parents=True)
    tree = work / "tree"
    shutil.copytree(template, tree)
    return tree


def _files_under(root: Path) -> dict[str, bytes]:
    return {str(path.relative_to(root)): path.read_bytes()
            for path in sorted(root.rglob("*")) if path.is_file()}


def _write_view(work: Path, tree: Path, pid: int) -> None:
    """The view document a live TUI writes: the stand-in's pid, the fixture
    root and one job, so `view` answers as it would for a person."""
    from chemchi.core import steer

    document = {
        "schema": steer.STEER_SCHEMA,
        "pid": pid,
        "host": steer.host_name(),
        "root": str(tree),
        "updated_unix_s": time.time(),
        "job": {"label": "opt_done", "file": str(tree / "opt_done" / "job.out")},
        "geometry": {"shown": "latest", "following": True},
        "atoms_shown": 3,
        "mode": None,
        "selection": [0, 1],
        "picks": [0, 1],
        "measurement": {"kind": "distance", "value": 0.96},
    }
    path = Path(work / "state") / "chemchi" / steer.view_path(pid).name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document))


def _run_invocation(case: Case, tree: Path, fixture: Path, work: Path,  # noqa: PLR0913
                    standins: Path, helper_pid: int | None,
                    selected: list[str] | None, env: dict[str, str]) -> Outcome:
    """Run one invocation against one tree at `work`'s fixed paths. The
    fixture tree is already prepared, so a scenario's steps share it."""
    if case.parser:
        argv = [sys.executable, "-c", PARSER_HELPER, *(selected or [])]
    else:
        root = f"fakehost:{fixture}" if case.remote else str(fixture)
        args = [arg.replace(FIXTURE_TOKEN, str(fixture)) for arg in case.args]
        argv = [sys.executable, "-m", "chemchi", "--root", root, *args]
    if (case.command == "view" and not case.remote and not case.parser
            and helper_pid is not None):
        _write_view(work, fixture, helper_pid)
    process = subprocess.Popen(
        argv, cwd=str(fixture), env=env, text=True, start_new_session=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    timed_out = False
    try:
        stdout, stderr = process.communicate(timeout=INVOCATION_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        stdout, stderr = process.communicate()
        stderr = (stderr or "") + (f"\ntimed out after {INVOCATION_TIMEOUT_S:g} s")
    outcome = Outcome(stdout or "", stderr or "", process.returncode, timed_out)
    if case.writer:
        outcome.files = _files_under(fixture)
    return outcome


def run_case(case: Case, tree: Path, template: Path, work: Path,  # noqa: PLR0913
             standins: Path, helper_pid: int | None, selected: list[str] | None) -> Outcome:
    """Run one case against one tree at `work`'s fixed paths."""
    fixture = _prepare_work(work, template)
    env = _case_environment(tree, work, standins)
    return _run_invocation(case, tree, fixture, work, standins, helper_pid,
                           selected, env)


def run_scenario(scenario: Scenario, tree: Path, template: Path, work: Path,  # noqa: PLR0913
                 standins: Path, helper_pid: int | None = None,
                 selected: list[str] | None = None, reset: bool = True) -> list[Outcome]:
    """Run one scenario's steps in order against one tree.

    The work folder is prepared once, before the first step, and never reset
    between steps: a later step reads what an earlier one left. A step whose
    `before` raises is a setup failure -- reported, and never a skip -- and
    the steps after it are marked the same way.
    """
    fixture = _prepare_work(work, template) if reset else work / "tree"
    env = _case_environment(tree, work, standins)
    outcomes: list[Outcome] = []
    failed = False
    for step in scenario.steps:
        if failed:
            outcomes.append(Outcome(
                stderr="scenario setup failed: an earlier step failed\n",
                code=-1, setup_failed=True))
            continue
        if step.before is not None:
            try:
                step.before(fixture)
            except Exception as exc:  # a setup failure is a difference, never a skip
                outcomes.append(Outcome(
                    stderr=f"scenario setup failed: {exc}\n", code=-1,
                    setup_failed=True))
                failed = True
                continue
        outcomes.append(_run_invocation(
            step.case, tree, fixture, work, standins, helper_pid, selected, env))
    return outcomes


# --- comparison --------------------------------------------------------------


@dataclass
class Difference:
    stream: str
    old: str
    new: str
    binary: bool = False


def _text(data: bytes) -> str | None:
    """The file's text, or None when it is not text."""
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def compare_outcomes(case: Case, old: Outcome, new: Outcome,
                     scratch: Path) -> list[Difference]:
    differences: list[Difference] = []
    if old.setup_failed or new.setup_failed:
        # A scenario whose setup failed is a failing scenario, even when both
        # trees failed the same way: never an empty successful comparison.
        differences.append(Difference(
            "setup", normalise(old.stderr, scratch),
            normalise(new.stderr, scratch)))
    if old.timed_out or new.timed_out:
        differences.append(Difference(
            "timeout", f"OLD: {'timed out' if old.timed_out else 'finished'}",
            f"NEW: {'timed out' if new.timed_out else 'finished'}"))
    for stream in ("stdout", "stderr"):
        before = normalise(getattr(old, stream), scratch)
        after = normalise(getattr(new, stream), scratch)
        if before != after:
            differences.append(Difference(stream, before, after))
    if old.code != new.code:
        differences.append(Difference("exit", str(old.code), str(new.code)))
    if case.writer and old.files is not None and new.files is not None:
        for name in sorted(set(old.files) | set(new.files)):
            before = old.files.get(name)
            after = new.files.get(name)
            if before == after:
                continue
            before_text = "" if before is None else _text(before)
            after_text = "" if after is None else _text(after)
            if before is None or after is None or before_text is None or after_text is None:
                differences.append(Difference(
                    f"file {name}",
                    "<absent>" if before is None else f"<{len(before)} bytes>",
                    "<absent>" if after is None else f"<{len(after)} bytes>",
                    binary=True))
            else:
                differences.append(Difference(
                    f"file {name}", normalise(before_text, scratch),
                    normalise(after_text, scratch)))
    return differences


def _block(case: Case, difference: Difference) -> str:
    lines = ["=" * 72, f"case: {case.label}",
             f"command: {case.display()}",
             f"stream: {difference.stream}"]
    if difference.binary:
        lines += [f"OLD {difference.old}", f"NEW {difference.new}"]
    else:
        lines += list(difflib.unified_diff(
            difference.old.splitlines(), difference.new.splitlines(),
            fromfile="OLD", tofile="NEW", lineterm=""))
    return "\n".join(lines)


# --- the run -----------------------------------------------------------------


def _usage(parser: argparse.ArgumentParser, argv: list[str] | None) -> argparse.Namespace:
    parser.add_argument("old", nargs="?", metavar="OLD",
                        help="a directory holding src/chemchi, or a git ref")
    parser.add_argument("new", nargs="?", metavar="NEW",
                        help="the same for the new tree (default: this checkout)")
    parser.add_argument("--only", action="append", default=[], metavar="NAME",
                        help="restrict the run to this command (repeatable)")
    parser.add_argument("--list", action="store_true",
                        help="print the matrix's command lines and exit")
    parser.add_argument("--jobs", type=int, default=min(MAX_JOBS, os.cpu_count() or 1),
                        metavar="N", help="parallel workers (default: %(default)s)")
    args = parser.parse_args(argv)
    known = set(MATRIX)
    unknown = [name for name in args.only if name not in known]
    if unknown:
        parser.error(f"unknown command for --only: {unknown[0]}")
    if not args.list and args.old is None:
        parser.error("OLD is required unless --list is given")
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")
    return args


def _list_cases(cases: list[Case]) -> str:
    lines = []
    for case in cases:
        if case.parser:
            lines.append(f"parser       {case.display()}")
            continue
        if case.command == "view" and not case.remote:
            kind = "tui"
        else:
            kind = "remote" if case.remote else "text"
        if case.writer:
            kind += "+files"
        lines.append(f"{kind:12} {case.display()}")
    seen = set()
    for case in cases:
        if case.parser or case.command in seen or not case.command:
            continue
        seen.add(case.command)
        note = MATRIX[case.command].note
        if note:
            lines.append(f"note         {case.command}: {note}")
    return "\n".join(lines)


def _start_helper() -> subprocess.Popen:
    # A test may name its own helper through this variable, so it can tell its
    # run's helper from a concurrently running one.
    token = os.environ.get("CHEMCHI_COMPARE_TUI_TOKEN") or TUI_HELPER_TOKEN
    source = f"import time; time.sleep(3600)  # {token}"
    return subprocess.Popen([sys.executable, "-c", source],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)


def _stop_helper(helper: subprocess.Popen) -> None:
    try:
        os.killpg(helper.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        helper.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(helper.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        helper.wait()


@dataclass
class _Comparison:
    """One run's fixed inputs, and the unit of work a worker takes: either a
    single matrix case or one whole scenario."""

    old_tree: Path
    new_tree: Path
    template: Path
    standins: Path
    helper_pid: int | None
    chosen: list[str] | None
    scratch: Path

    def unit(self, indexed):
        index, (kind, payload) = indexed
        work = self.scratch / f"unit-{index}"
        if kind == "case":
            old = run_case(payload, self.old_tree, self.template, work,
                           self.standins, self.helper_pid, self.chosen)
            new = run_case(payload, self.new_tree, self.template, work,
                           self.standins, self.helper_pid, self.chosen)
            return [(payload, old, new)]
        old = run_scenario(payload, self.old_tree, self.template, work,
                           self.standins, self.helper_pid, self.chosen,
                           reset=True)
        new = run_scenario(payload, self.new_tree, self.template, work,
                           self.standins, self.helper_pid, self.chosen,
                           reset=True)
        return [(step.case, before, after) for step, before, after
                in zip(payload.steps, old, new)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="compare_trees.py",
        description="Compare every chemchi invocation between two trees.")
    args = _usage(parser, argv)
    selected = set(args.only) if args.only else None
    base_cases = _matrix_cases(selected)
    scenario_units = scenarios(selected, base_cases)
    cases = [*base_cases, *(step.case for scenario in scenario_units
                            for step in scenario.steps)]
    if args.list:
        print(_list_cases(cases))
        return 0

    scratch = Path(tempfile.mkdtemp(prefix="chemchi-compare-"))
    helper = None
    try:
        old_tree = resolve_tree(args.old, scratch / "old")
        new_tree = (resolve_tree(args.new, scratch / "new") if args.new
                    else CHECKOUT)
        template = build_fixtures(scratch / "fixtures")
        standins = build_standins(scratch / "bin")
        needs_tui = any(case.command == "view" and not case.remote and not case.parser
                        for case in cases)
        if needs_tui:
            helper = _start_helper()
        helper_pid = helper.pid if helper is not None else None
        blocks: list[str] = []
        invocations = len(cases)
        differences = 0
        units = ([("case", case) for case in base_cases]
                 + [("scenario", scenario) for scenario in scenario_units])
        comparison = _Comparison(
            old_tree, new_tree, template, standins, helper_pid,
            sorted(selected) if selected else None, scratch)
        jobs = min(args.jobs, len(units)) or 1
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(comparison.unit, enumerate(units)))
        for pairs in results:
            for case, old, new in pairs:
                for difference in compare_outcomes(case, old, new, scratch):
                    blocks.append(_block(case, difference))
                    differences += 1
        if blocks:
            print("\n".join(blocks))
        print(f"{invocations} invocation(s), {differences} difference(s)")
        return 1 if differences else 0
    except UsageError as exc:
        print(f"compare_trees: {exc}", file=sys.stderr)
        return 2
    finally:
        if helper is not None:
            _stop_helper(helper)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
