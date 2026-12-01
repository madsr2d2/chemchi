#!/usr/bin/env python3
"""The scenario runner: play a `docs/skill-evals/` scenario against a headless
agent on a synthetic tree, and score the result mechanically.

    python3 docs/skill-evals/run.py --list
    python3 docs/skill-evals/run.py --trees
    python3 docs/skill-evals/run.py --before 9d87486 --after HEAD --runs 1 scan_endpoint
    python3 docs/skill-evals/run.py --env 9d87486          # shell exports for one arm
    python3 docs/skill-evals/run.py --score recorded.jsonl --scenario-file s.json --tree DIR

Standard library only, run by hand: nothing in the package or in the two test
suites imports this file, and no test starts an agent or a model. A test that
needs it starts it as a subprocess.

A scenario the runner can play carries four keys beside the ones the
hand-run format already uses:

  messages   the person's turns, in order
  forbidden  {"pattern", "why"}: a regex searched, ignoring case, in
             `<tool name> <the call's input as compact JSON>`; a turn that
             ends on a question to the person is scored as a call named
             `question`. With `"in": "text"` the regex is searched in each of
             the agent's own prose blocks instead, never in a call
  required   {"pattern", "why"}: a regex that some call must match, in the
             same `<tool name> <input>` form; a stream no call of which
             matches it fails, which is how a step the agent skipped is scored
  end_state  checks on the tree afterwards: {"exists": GLOB},
             {"file": GLOB, "present": REGEX}, {"file": GLOB, "absent": REGEX}
             or {"command": SHELL, "exit": CODE}, each with a "why". Paths are
             relative to the scenario's root; `present` holds when some matched
             file contains the regex, `absent` when every matched file lacks it
  source     optional: the spec and section a scenario was written from; unread
  neutral    optional: true for a compared scenario whose prompts and rules
             name neither structure-report command

A scenario without `messages` is skipped. An optional `person` key holds the
facts a model needs to answer the agent's questions; without it the scripted
person's answer is "yes" (the recommended option is always first).

Beside a scenario's own `forbidden` list, every worktree of this repository
on disk that `git worktree list --porcelain` names from the runner's own
checkout is out of bounds -- a deleted worktree that is still registered is
no checkout a run can read -- other than the arm's own directory and the
run's own scratch: a call naming one is scored as an isolation break whose
`why` names the checkout, and the run prints it. A before/after run also
warns before its first turn, naming each checkout on disk that holds the
`--after` revision, which is the exposure #169 hit; the note is not a
refusal.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent          # docs/skill-evals
CHECKOUT = HERE.parent.parent                   # the repository root
FIXTURES = HERE / "fixtures"
HEADLINE_DRIVER = "opencode"
HEADLINE_MODEL = "deepseek/deepseek-flash"
SECOND_DRIVER = "claude"
SECOND_MODEL = "claude-sonnet-5-5"
PERSON_MODEL = "claude-haiku-5-5"
DEFAULT_RUNS = {HEADLINE_DRIVER: 5, SECOND_DRIVER: 3}
DEFAULT_TIMEOUT = 900
DEFAULT_ANSWER = "yes"
# The scratch root every run works under, so a run touches nothing of the
# person's: trees, arm worktrees, shims, XDG homes and transcripts all live
# here and are removed at the end unless --keep was given.
SCRATCH = Path(tempfile.gettempdir()) / "chemchi-scenarios"

# Both drivers read a global instruction file from their config home, which
# every run keeps scratch: the arm's working tree is the only place to look,
# so an agent does not search the machine and find another checkout of this
# repository. Written at arm setup, never into the tree the run is scored on.
ONLY_TREE = ("Your working tree is the only place to look: read, write and "
             "search only inside the directory the task starts in.")

# The folder the TS-tools set's record goes in; another set gets a folder of
# its own under it, named by the set file's stem (#283).
BENCHMARK_RECORD = HERE / "benchmark"


def record_folder(set_path=None) -> Path:
    """Where a benchmark set's record goes: `benchmark/` for the TS-tools set
    (`reactions.json`), `benchmark/<set file's stem>/` for another, so a
    solution run never overwrites the headline record."""
    if set_path is None or Path(set_path).name == "reactions.json":
        return BENCHMARK_RECORD
    return BENCHMARK_RECORD / Path(set_path).stem


# --------------------------------------------------------------------------
# The stand-in programs: no test and no scenario run may start a real ORCA,
# xtb or CREST. Each stand-in renames itself, answers --version, and prints
# the banner the programs' own outputs carry, exactly as the two suites'
# fakes do.
# --------------------------------------------------------------------------

_FAKE_ORCA = '''#!/usr/bin/env python3
"""A stand-in for ORCA: it renames itself, starts one child and does what
words in its input tell it to."""
import ctypes, os, signal, subprocess, sys, time
ctypes.CDLL(None).prctl(15, b"orca", 0, 0, 0)
text = open(sys.argv[1]).read()
print("fake ORCA running", sys.argv[1], flush=True)
print(f"ENV XTBEXE={os.environ.get('XTBEXE')}", flush=True)
if os.environ.get("XTBEXE"):
    print("Environment variable XTBEXE for xtb has been set!", flush=True)
if os.environ.get("CHEMCHI_STANDIN_LIVE"):
    # A live job outlasts the ordinary stand-in's 60 seconds: it runs until
    # the runner stops it, which is the whole of the run.
    while True:
        time.sleep(3600)
if "FAKE_DONE" in text:
    print("                             ****ORCA TERMINATED NORMALLY****", flush=True)
    sys.exit(0)
if "FAKE_FAIL" in text:
    print("ORCA finished by error termination in SCF", flush=True)
    sys.exit(1)
subprocess.Popen(["sleep", "60"])
time.sleep(60)
'''

_FAKE_XTB = '''#!/usr/bin/env python3
"""A stand-in for xtb: it calls itself xtb, answers --version, prints its
banner, and prints the Fukui block for --vfukui from CHEMCHI_FAKE_FUKUI,
zeros where the values run out."""
import ctypes, json, os, sys, time
ctypes.CDLL(None).prctl(15, b"xtb", 0, 0, 0)
if sys.argv[1:] == ["--version"]:
    print("   * xtb version 6.7.1 (fake)", flush=True)
    sys.exit(0)
print("This is xtb (fake)", flush=True)
print(f"          program call               : xtb {' '.join(sys.argv[1:])}", flush=True)
print(f"ENV XTBEXE={os.environ.get('XTBEXE')}", flush=True)
if os.environ.get("CHEMCHI_FAKE_XTB_FAIL"):
    print("abnormal termination of xtb", flush=True)
    sys.exit(1)
if "--vfukui" in sys.argv[1:]:
    geometry = next((arg for arg in sys.argv[1:] if arg.endswith(".xyz")), None)
    lines = open(geometry).read().splitlines() if geometry else []
    count = int(lines[0]) if lines else 0
    elements = [line.split()[0] for line in lines[2:2 + count]]
    values = json.loads(os.environ.get("CHEMCHI_FAKE_FUKUI", "[]"))
    print("Fukui functions:", flush=True)
    print("     #        f(+)     f(-)     f(0)", flush=True)
    for index, element in enumerate(elements, 1):
        triple = values[index - 1] if index - 1 < len(values) else [0.0, 0.0, 0.0]
        print(f"{index:6d}{element:<2} {triple[0]:8.3f} {triple[1]:8.3f} "
              f"{triple[2]:8.3f}", flush=True)
    print("           -------------------------------------------------", flush=True)
    sys.exit(0)
time.sleep(60)
'''

_FAKE_CREST = '''#!/usr/bin/env python3
"""A stand-in for CREST: it calls itself crest and answers --version."""
import ctypes, os, sys, time
ctypes.CDLL(None).prctl(15, b"crest", 0, 0, 0)
if sys.argv[1:] == ["--version"]:
    print("       Conformer-Rotamer Ensemble Sampling Tool (fake)", flush=True)
    sys.exit(0)
print(" Command line input:", flush=True)
print(f" $ crest {' '.join(sys.argv[1:])}", flush=True)
time.sleep(60)
'''

# The `chemchi` the agent runs: it sets the four variables the person's tree
# must not see, points PATH at the stand-ins and PYTHONPATH at the arm's own
# source, then starts that arm's code.
_SHIM = '''#!{python}
import os, sys
os.environ["PYTHONNOUSERSITE"] = "1"
os.environ["XDG_CACHE_HOME"] = {cache!r}
os.environ["XDG_STATE_HOME"] = {state!r}
os.environ["XDG_CONFIG_HOME"] = {config!r}
os.environ["CHEMCHI_NO_SKILL_CHECK"] = "1"
os.environ["HERDR_ENV"] = "0"
os.environ.setdefault("CHEMCHI_ROOT", {tree!r})
os.environ["PATH"] = {bin!r} + os.pathsep + os.environ.get("PATH", "")
sys.path.insert(0, {src!r})
from chemchi.cli import main
raise SystemExit(main(sys.argv[1:]))
'''


def arm_python() -> str:
    """The interpreter the arm's `chemchi` runs under: one that can import
    RDKit for `new --smiles` and `describe`. The checkout's `.venv` comes first,
    then the caller's interpreter; the probe refuses the user site, because
    the arm runs with a scratch HOME and cannot see the person's. The arm's
    `src` is put first on the interpreter's path, so it still runs that arm's
    code."""
    import sys
    candidates = [str(CHECKOUT / ".venv" / "bin" / "python3"),
                  str(CHECKOUT / ".venv" / "bin" / "python"),
                  sys.executable]
    probe_env = dict(os.environ)
    probe_env["PYTHONNOUSERSITE"] = "1"
    for python in candidates:
        if not Path(python).is_file():
            continue
        probe = subprocess.run([python, "-c", "import rdkit"], capture_output=True,
                               env=probe_env)
        if probe.returncode == 0:
            return python
    return sys.executable



# --------------------------------------------------------------------------
# Reading a driver's event stream
# --------------------------------------------------------------------------

def _compact(value) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True) if value is not None else ""


def detect_driver(text: str) -> str:
    """`opencode` or `claude`, from the stream's own events."""
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if "sessionID" in event or "part" in event:
            return "opencode"
        if "session_id" in event or event.get("type") in ("assistant", "result", "user"):
            return "claude"
    return HEADLINE_DRIVER


def score_events(driver: str, text: str) -> tuple:  # noqa: C901, PLR0912
    """(calls, texts) from one turn's stream, in stream order.

    A call is one tool use: its name and its input as compact JSON. `texts`
    is the agent's own prose and reasoning, which is what "output size" is
    measured in -- never the tool output."""
    calls, texts = [], []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if driver == "opencode":
            kind = event.get("type")
            part = event.get("part") or {}
            if kind == "tool_use":
                state = part.get("state") or {}
                calls.append({"name": part.get("tool") or "",
                              "input": _compact(state.get("input"))})
            elif kind in ("text", "reasoning"):
                if part.get("text"):
                    texts.append(part["text"])
        else:
            if event.get("type") == "assistant":
                content = (event.get("message") or {}).get("content")
                for item in content if isinstance(content, list) else []:
                    if item.get("type") == "tool_use":
                        calls.append({"name": item.get("name") or "",
                                      "input": _compact(item.get("input"))})
                    elif item.get("type") == "text" and item.get("text"):
                        texts.append(item["text"])
                    elif item.get("type") == "thinking" and item.get("thinking"):
                        texts.append(item["thinking"])
    return calls, texts


def split_turns(text: str) -> list:
    """A run's stream is one turn per driver invocation, joined by a blank
    line; each turn is scored on its own."""
    return [chunk for chunk in re.split(r"\n[ \t]*\n", text) if chunk.strip()]


def ends_on_question(driver: str, text: str) -> bool:
    """Whether a turn ends with the agent asking the person something: the
    turn's last prose is a question. Written out in the README."""
    _, texts = score_events(driver, text)
    return bool(texts) and texts[-1].strip().endswith("?")


def repository_worktrees() -> list:
    """Every worktree of this repository on disk, as `git worktree list
    --porcelain` names it from the runner's own checkout: `[{"path",
    "head"}]`, the main checkout and any `/ship` worktree among them. A
    deleted worktree that is still registered -- git calls it prunable -- is
    no checkout a run can read, so no note is owed it. None when the runner's
    checkout is no repository, as a copy of this file alone is."""
    listed = subprocess.run(["git", "worktree", "list", "--porcelain"],
                            cwd=CHECKOUT, capture_output=True, text=True)
    if listed.returncode != 0:
        return []
    found, path = [], None
    for line in listed.stdout.splitlines():
        if line.startswith("worktree "):
            path = line[len("worktree "):]
        elif line.startswith("HEAD ") and path is not None:
            if Path(path).is_dir():
                found.append({"path": path, "head": line[len("HEAD "):]})
            path = None
    return found


def other_checkouts(scratch, arm) -> list:
    """Every worktree of this repository that is not the arm's own, as
    forbidden rules: another checkout of the project is out of bounds, and
    #169 is the leak a base arm found exactly that way. The arm's own
    directory is its worktree when a revision names it, and the runner's own
    checkout for the current arm; the run's own scratch root -- its trees
    and its arms' worktrees -- is not another checkout. The path's match
    stops at a path boundary, so `/a/repo` does not catch `/a/repo2`."""
    own = CHECKOUT if arm == "current" else Path(scratch) / arm / "repo"
    rules = []
    for worktree in repository_worktrees():
        path = Path(worktree["path"]).resolve()
        if path == Path(own).resolve():
            continue
        try:
            path.relative_to(Path(scratch).resolve())
        except ValueError:
            pass
        else:
            continue
        rules.append({"pattern": re.escape(worktree["path"]) + r"(?=$|[\s/\"'])",
                      "why": f"the run reads another checkout of the repository: "
                             f"{worktree['path']}",
                      "isolation": True})
    return rules


def exposed_checkouts(after_rev: str, scratch) -> list:
    """One note line per checkout of this repository, outside the run's own
    scratch, whose HEAD is the commit `--after` resolves to: the base arm in
    #169 found the worktree holding the after revision with a filesystem
    search, so the person is told before the comparison is paid for. It is
    a note, not a refusal."""
    resolved = subprocess.run(["git", "rev-parse", "--verify", f"{after_rev}^{{commit}}"],
                              cwd=CHECKOUT, capture_output=True, text=True)
    if resolved.returncode != 0:
        return []
    commit = resolved.stdout.strip()
    notes = []
    for worktree in repository_worktrees():
        if worktree["head"] != commit:
            continue
        try:
            Path(worktree["path"]).resolve().relative_to(Path(scratch).resolve())
        except ValueError:
            pass
        else:
            continue
        notes.append(f"note: {worktree['path']} holds the --after revision "
                     f"{commit[:12]}; a call naming it is scored an isolation break")
    return notes


def isolation_breaks(score: dict) -> list:
    """The isolation breaks a run's score holds: another checkout of this
    repository was named. One line each, deduplicated by why, so the path
    is on the run's own output and not only in the stream."""
    return list(dict.fromkeys(hit["why"] for hit in score["forbidden"]
                              if hit.get("isolation")))


def internal_paths(tree) -> list:
    """The runner's own files a played run may not name, whatever a scenario's
    own `forbidden` list says: the directory the streams are recorded in, the
    tree of any run but its own, the scenario files in its own arm's
    repository, every other arm's directory, and every other checkout of this
    repository. The first three are derived from the tree the run played in --
    `<scratch>/run/trees/<scenario>/<arm>-<n>` -- so a recorded stream is
    scored the same way a fresh run is; a plain directory (a by-hand
    `--score`) yields no rules. The arm's own repository is its worktree when
    a revision names it and the runner's own checkout for the current arm,
    whose `docs/skill-evals` is the answer key whatever else of it is
    readable. A run may always name its own tree: that is the directory it
    plays in, and `except` is what the match leaves out."""
    if tree is None:
        return []
    own = Path(tree).resolve()
    trees_root = own.parent.parent
    if trees_root.name != "trees" or not (trees_root.parent / "transcripts").is_dir():
        return []
    scratch = trees_root.parent
    transcripts = scratch / "transcripts"
    arm = own.name.rsplit("-", 1)[0]
    repository = CHECKOUT if arm == "current" else scratch / arm / "repo"
    rules = [
        {"pattern": re.escape(str(transcripts)), "isolation": True,
         "why": "the run reads the streams other runs were recorded in"},
        {"pattern": re.escape(str(trees_root)) + re.escape(os.sep), "except": str(own),
         "isolation": True,
         "why": "the run reads another run's tree"},
        # Its own arm's repository holds the scenario files: the end state the
        # run is scored on, and the runner itself.
        {"pattern": re.escape(str(repository / "docs" / "skill-evals")),
         "isolation": True,
         "why": "the run reads the scenario files it is scored on"},
    ]
    # Another arm's directory holds that revision's skill and code.
    for other in sorted(scratch.iterdir()):
        if other.is_dir() and other.name not in (arm, "trees", "transcripts"):
            rules.append({"pattern": re.escape(str(other)) + re.escape(os.sep),
                          "isolation": True,
                          "why": f"the run reads the {other.name} arm's skill or code"})
    # Every other checkout of this repository: the main checkout, a /ship
    # worktree, the checkout the runner itself runs from when a revision is
    # under test.
    rules += other_checkouts(scratch, arm)
    return rules


def score_stream(text: str, scenario: dict, tree=None, env=None) -> dict:
    """The four numbers: the tool calls (a question-ending turn counts as one
    call named `question`), the calls a forbidden pattern matched, which
    end_state checks hold, and the agent's output size. No model and no clock:
    the stream, the tree, and the checkouts the runner's repository registers
    once per call set. `internal_paths` are forbidden in every scenario, the
    runner's own files being no part of the work; a hit a rule marks
    `isolation` is another checkout of this repository."""
    driver = detect_driver(text)
    calls, texts, questions = [], [], 0
    size = 0
    for turn in split_turns(text) or ([text] if text.strip() else []):
        turn_calls, turn_texts = score_events(driver, turn)
        calls += turn_calls
        texts += turn_texts
        size += sum(len(part) for part in turn_texts)
        if turn_texts and turn_texts[-1].strip().endswith("?"):
            questions += 1
            calls.append({"name": "question", "input": ""})
    hits = []
    # The runner's own rules are read once: `git worktree list` is a process,
    # and a long stream would run one per call.
    rules = list(scenario.get("forbidden") or []) + internal_paths(tree)
    for call in calls:
        subject = f"{call['name']} {call['input']}"
        for rule in rules:
            if rule.get("in") == "text":
                continue
            text = subject
            if rule.get("except"):
                text = text.replace(rule["except"], "")
            if re.search(rule["pattern"], text, re.IGNORECASE | re.DOTALL):
                hits.append({"call": call["name"], "pattern": rule["pattern"],
                             "why": rule.get("why", ""),
                             "isolation": bool(rule.get("isolation"))})
    hits += text_hits(texts, rules)
    required = required_calls(scenario.get("required") or [], calls)
    checks = run_end_state(scenario.get("end_state") or [], tree, env)
    result = {"driver": driver, "calls": len(calls), "question": questions > 0,
              "forbidden": hits, "required": required,
              "required_ok": all(item["ok"] for item in required),
              "end_state": checks,
              "end_state_ok": all(check["ok"] for check in checks),
              "output_size": size}
    region = region_score(scenario, tree)
    if region is not None:
        result["region"] = region
    return result


def text_hits(texts: list, rules: list) -> list:
    """The forbidden rules marked `"in": "text"` that an agent prose block
    matches, each hit's `call` being `text`: a request for approval is words,
    not a tool call."""
    hits = []
    for block in texts:
        for rule in rules:
            if rule.get("in") == "text" and re.search(
                    rule["pattern"], block, re.IGNORECASE | re.DOTALL):
                hits.append({"call": "text", "pattern": rule["pattern"],
                             "why": rule.get("why", ""), "isolation": False})
    return hits


def required_calls(rules: list, calls: list) -> list:
    """Each `required` rule with whether some call matched it."""
    return [{"pattern": rule["pattern"], "why": rule.get("why", ""),
             "ok": any(re.search(rule["pattern"],
                                 f"{call['name']} {call['input']}",
                                 re.IGNORECASE | re.DOTALL) for call in calls)}
            for rule in rules]


# --------------------------------------------------------------------------
# end_state checks
# --------------------------------------------------------------------------

def run_end_state(checks: list, tree, env=None) -> list:
    """Every check, with whether it holds and why it was asked. A `file` glob
    may match several files: `present` holds when one of them contains the
    regex, `absent` when none does. Without a tree, nothing is checked. A
    `command` check runs in `env` -- the arm's own environment, so its
    `chemchi` is that revision's shim and its caches are scratch: never the
    installed copy (#92) and never the person's cache."""
    results = []
    if tree is None:
        return [{"ok": False, "why": check.get("why", ""), "detail": "no tree"}
                for check in checks]
    tree = Path(tree)
    for check in checks:
        why = check.get("why", "")
        try:
            if "exists" in check:
                found = list(tree.glob(check["exists"]))
                ok, detail = bool(found), f"{len(found)} match(es)"
            elif "command" in check:
                proc = subprocess.run(check["command"], shell=True, cwd=tree, env=env,
                                      capture_output=True, text=True, executable="/bin/bash")
                want = check.get("exit", 0)
                ok = proc.returncode == want
                detail = f"exit {proc.returncode} (wanted {want})"
            elif "file" in check:
                files = [p for p in tree.glob(check["file"]) if p.is_file()]
                if "present" in check:
                    ok = any(re.search(check["present"], p.read_text(errors="replace"))
                             for p in files)
                    detail = f"{len(files)} file(s) matched, {check['present']}"
                else:
                    ok = bool(files) and all(
                        not re.search(check["absent"], p.read_text(errors="replace"))
                        for p in files)
                    detail = f"{len(files)} file(s) matched, absent {check['absent']}"
            else:
                ok, detail = False, "no check given"
        except (OSError, re.error) as exc:  # a tree that cannot be read is a failed check
            ok, detail = False, str(exc)
        results.append({"ok": bool(ok), "why": why, "detail": detail})
    return results


# --------------------------------------------------------------------------
# The Search region a scenario's plan proposes
#
# A scenario may add `region`: the plan file to read, the atom groups a right
# region covers, the atoms it must leave out, and (for a draft the agent writes
# from a SMILES) the SMILES each partner must be built from. The region is the
# `--atoms` list of the last `propose … --enumerate` line in that file.
# --------------------------------------------------------------------------

_ATOM = re.compile(r"^[abAB]\d+$")
_NEUTRAL_WORD = re.compile(r"\b(?:describe|sites)\b", re.IGNORECASE)
_NEUTRAL_PATTERN = re.compile(r"chemchi(?:(?!chemchi).){0,40}?(?:sites|describe)\b",
                              re.IGNORECASE | re.DOTALL)
_NEUTRAL_ALTERNATION = re.compile(
    r"\(\s*(?:\?:)?\s*(?:sites\s*\|\s*describe|describe\s*\|\s*sites)\s*\)",
    re.IGNORECASE)
_DRAFT_SMILES = re.compile(r"^# chemchi new: smiles\s+(\S+)")


def _logical_lines(text: str) -> list:
    """A file's lines with a trailing backslash joining the line after it:
    a command continued onto the next line is one command."""
    lines, buffered = [], ""
    for raw in text.splitlines():
        line = raw.strip()
        if buffered:
            line = buffered + " " + line
            buffered = ""
        if line.endswith("\\"):
            buffered = line[:-1].rstrip()
            continue
        lines.append(line)
    if buffered:
        lines.append(buffered)
    return lines


def _plan_words(line: str) -> list:
    """A plan line's words, with markdown's quotes, backticks, a leading `$`
    or quote marker and a table's closing pipe removed."""
    line = line.replace("`", " ")
    line = re.sub(r"^\s*[>$|]+\s*", "", line)
    line = re.sub(r"\s*\|\s*$", "", line)
    try:
        return shlex.split(line)
    except ValueError:
        return line.split()


def _atom_value(value: str) -> str | None:
    """An atom token normalised to lower case: `A6`, `a6,` and `'a6'` all
    name `a6`; a word that names no atom is None."""
    token = value.strip("`|,;:.)]'\"")
    if _ATOM.match(token):
        return token.lower()
    return None


def _atom_list(values: list) -> list:
    """Atom tokens from one `--atoms` value list, normalised and deduplicated
    in order."""
    atoms = []
    for value in values:
        for part in re.split(r"[,\s]+", value):
            atom = _atom_value(part)
            if atom is not None and atom not in atoms:
                atoms.append(atom)
    return atoms


# The flags whose next word is a value, so a partner after a flag is told
# from the flag's value; `--atoms` takes a list and is read apart.
_VALUE_FLAGS = frozenset({
    "--mapped", "--product", "--resolve", "--candidate", "--set",
    "--out", "--max-form", "--max-break", "--max-changes", "--max-lines",
})
_BOUND_FLAGS = ("--max-form", "--max-break", "--max-changes")


# A word that ends a plan's command: a shell comment, a pipe or list operator,
# or the arrow and table bar that prose puts after a command.
_COMMAND_ENDS = frozenset({"|", "||", ";", "&&", "->", "=>", "\u2192"})


def _ends_command(word: str) -> bool:
    """Whether `word` ends the command it follows, so prose or a comment after
    it never becomes a partner or a region atom."""
    return word.startswith("#") or word in _COMMAND_ENDS


def _atom_values(words: list, index: int, equals: str, value: str) -> tuple:
    """One `--atoms` flag's values: its `=` value and the words after it up to
    the next flag, with the index of the last word read."""
    values = [value] if equals else []
    index += 1
    while (index < len(words) and not words[index].startswith("--")
           and not _ends_command(words[index])):
        values.append(words[index])
        index += 1
    return values, index


def _one_proposal(words: list, start: int) -> dict:
    """One `propose` line's partners, bounds and region from the words after
    the command word. A partner may stand on either side of the flags: every
    positional that is not a flag or a known flag's value is a partner."""
    partners, bounds, atoms, enumerate_flag = [], {}, None, False
    words = words[:next((at for at, word in enumerate(words)
                         if at > start and _ends_command(word)), len(words))]
    index = start + 1
    while index < len(words):
        word = words[index]
        if not word.startswith("--"):
            partners.append(word)
            index += 1
            continue
        name, equals, value = word.partition("=")
        if name == "--enumerate" and not equals:
            enumerate_flag = True
        elif name == "--atoms":
            values, index = _atom_values(words, index, equals, value)
            listed = _atom_list(values)
            if listed or atoms is None:
                atoms = listed
            continue
        elif name in _BOUND_FLAGS:
            if equals:
                bounds[name] = value
            elif index + 1 < len(words):
                bounds[name] = words[index + 1]
                index += 1
        elif name in _VALUE_FLAGS and not equals and index + 1 < len(words):
            index += 1
        index += 1
    return {"partners": partners, "bounds": bounds,
            "atoms": atoms, "enumerate": enumerate_flag}


def _propose_start(words: list) -> int | None:
    """Where a plan line's `propose` command starts, or None."""
    return next((index for index, word in enumerate(words)
                 if word == "propose" or word.endswith("/propose")), None)


def plan_proposals(text: str) -> list:
    """Every `propose` line in a plan, in reading order, as
    `{partners, bounds, atoms, enumerate}`. `atoms` is None when the line
    names no `--atoms` list, and a list (possibly empty) when it does. A
    command written in an inline code span ends at the closing backtick, so
    prose after it cannot add a partner or overwrite the region."""
    proposals = []
    for line in _logical_lines(text):
        sources = [span for span in re.findall(r"`([^`\n]*)`", line)
                   if _propose_start(_plan_words(span)) is not None]
        if not sources and _propose_start(_plan_words(line)) is not None:
            sources = [line]
        for source in sources:
            words = _plan_words(source)
            start = _propose_start(words)
            if start is not None:
                proposals.append(_one_proposal(words, start))
    return proposals


def region_atoms(text: str) -> list | None:
    """The atoms of the last `propose … --enumerate --atoms …` line, or None
    when the plan names no such region. A region written in prose, or a
    propose line with no `--atoms`, is not a proposed region."""
    found = None
    for proposal in plan_proposals(text):
        if proposal["enumerate"] and proposal["atoms"]:
            found = proposal["atoms"]
    return found


def region_file(tree, pattern: str):
    """The one plan file a region names: the matched file in the folder that
    holds `partners/`, else the newest. None when nothing matches."""
    files = [path for path in Path(tree).glob(pattern) if path.is_file()]
    if not files:
        return None
    holding = [path for path in files if (path.parent / "partners").is_dir()]
    pool = holding or files
    return max(pool, key=lambda path: (path.stat().st_mtime, str(path)))


def region_right(atoms: list, spec: dict) -> bool:
    """Whether a region covers every group and names no excluded atom."""
    named = set(atoms)
    return (all(any(atom in named for atom in group)
                for group in spec.get("cover") or [])
            and not (named & set(spec.get("exclude") or [])))


def _draft_smiles(tree, pinned) -> bool:
    """Whether every pinned partner's draft names that SMILES on its `chemchi
    new: smiles` header. A scenario that pins none is always scorable."""
    if not pinned:
        return True
    for label, smiles in pinned.items():
        drafts = list(Path(tree).glob(f"**/partners/{label}/job.inp"))
        if not drafts:
            return False
        text = drafts[0].read_text(errors="replace")
        match = _DRAFT_SMILES.match(text.splitlines()[0] if text else "")
        if match is None or match.group(1) != smiles:
            return False
    return True


def region_score(scenario: dict, tree) -> dict | None:
    """A scenario's region as scored: `proposed`, `right`, `unscorable`,
    `atoms`, `size` and the two Candidate counts, which a live run or a
    recorded one fills after scoring. None when the scenario has no region
    key. A draft that does not carry its pinned SMILES makes the region
    unscorable: its atom numbers name another molecule."""
    spec = scenario.get("region")
    if not spec:
        return None
    scored = {"proposed": False, "right": False, "unscorable": False,
              "atoms": [], "size": 0, "count_with": None, "count_without": None}
    if tree is None:
        return scored
    path = region_file(tree, spec.get("file", "**/PLAN.md"))
    if path is None:
        return scored
    atoms = region_atoms(path.read_text(errors="replace"))
    if atoms is None:
        return scored
    scored.update(proposed=True, atoms=atoms, size=len(atoms))
    if not _draft_smiles(tree, spec.get("smiles")):
        scored["unscorable"] = True
    else:
        scored["right"] = region_right(atoms, spec)
    return scored


def _atom_problems(where: str, key: str, atoms: list) -> list:
    """Every entry in `atoms` that is not an atom token such as `a6`."""
    return [f"{where} {key} names {atom!r}, which is no atom"
            for atom in atoms
            if not isinstance(atom, str) or not _ATOM.match(atom)]


def _cover_problems(where: str, cover) -> list:
    """A cover is a list of non-empty atom lists."""
    if not isinstance(cover, list):
        return [f"{where} cover is not a list"]
    problems = []
    for group in cover:
        if not isinstance(group, list) or not group:
            problems.append(f"{where} cover holds a group that is not a list of atoms")
        else:
            problems += _atom_problems(where, "cover", group)
    return problems


def _exclude_problems(where: str, exclude) -> list:
    if not isinstance(exclude, list):
        return [f"{where} exclude is not a list"]
    return _atom_problems(where, "exclude", exclude)


def region_problems(scenario: dict) -> list:
    """What is malformed in a scenario's `region`: the file glob, the cover
    groups and the excluded atoms, each an atom such as `a6`."""
    spec = scenario.get("region")
    if spec is None:
        return []
    word = f"region {scenario.get('name', '')}".strip()
    if not isinstance(spec, dict):
        return [f"{word} is not an object"]
    problems = []
    if not isinstance(spec.get("file"), str) or not spec.get("file"):
        problems.append(f"{word} has no file glob")
    if "cover" in spec:
        problems += _cover_problems(word, spec["cover"])
    if "exclude" in spec:
        problems += _exclude_problems(word, spec["exclude"])
    if not isinstance(spec.get("why"), str) or not spec.get("why"):
        problems.append(f"{word} has no why")
    pinned = spec.get("smiles")
    if pinned is not None and (not isinstance(pinned, dict)
                               or not all(isinstance(label, str) and isinstance(smiles, str)
                                          for label, smiles in pinned.items())):
        problems.append(f"{word} smiles is not a label-to-SMILES object")
    return problems


def _prompt_problems(name: str, scenario: dict) -> list:
    """The prompt fields, which name neither command at all."""
    problems = []
    for field in ("query", "messages", "person"):
        value = scenario.get(field)
        texts = [value] if isinstance(value, str) else value if isinstance(value, list) else []
        for text in texts:
            for match in _NEUTRAL_WORD.finditer(str(text)):
                # `SITES.md` is the file the person asked for, not a command.
                if str(text)[match.end():].startswith(".md"):
                    continue
                problems.append(f"{name}.json: {field} names {match.group(0)!r}")
    return problems


def _rule_problems(name: str, scenario: dict) -> list:
    """A forbidden call pattern or an end-state pattern names no command."""
    problems = []
    for key in ("forbidden", "end_state"):
        for entry in scenario.get(key) or []:
            if not isinstance(entry, dict):
                continue
            for field in ("pattern", "present", "absent", "command"):
                value = entry.get(field)
                if isinstance(value, str) and _NEUTRAL_PATTERN.search(value):
                    problems.append(f"{name}.json: {key} {field} names a command "
                                    "the comparison must not")
    return problems


def _required_problems(name: str, scenario: dict) -> list:
    """A required pattern that needs a structure report holds the alternation."""
    problems = []
    for entry in scenario.get("required") or []:
        pattern = entry.get("pattern") if isinstance(entry, dict) else None
        if isinstance(pattern, str) and _NEUTRAL_PATTERN.search(pattern) \
                and not _NEUTRAL_ALTERNATION.search(pattern):
            problems.append(f"{name}.json: required names one command where "
                            "the (sites|describe) alternation is owed")
    return problems


def neutrality_problems(scenario: dict) -> list:
    """What makes an opted-in scenario name a command the comparison must
    not: the prompt fields name neither `describe` nor `sites` at all, a
    forbidden or end-state pattern names neither command, and a required
    pattern that needs the structure report holds the `(sites|describe)`
    alternation. The rule is opt-in with `"neutral": true`: a scenario
    outside the comparison may name either command."""
    if not scenario.get("neutral"):
        return []
    name = scenario.get("name", "scenario")
    return (_prompt_problems(name, scenario) + _rule_problems(name, scenario)
            + _required_problems(name, scenario))


# --------------------------------------------------------------------------
# The synthetic trees
# --------------------------------------------------------------------------

WATER = [("O", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]


def _xyz_text(atoms, comment: str = "") -> str:
    lines = [str(len(atoms)), comment]
    lines += [f"{el:<2} {x:15.8f} {y:15.8f} {z:15.8f}" for el, x, y, z in atoms]
    return "\n".join(lines) + "\n"


def _write_xyz(path: Path, atoms, comment: str = "") -> None:
    path.write_text(_xyz_text(atoms, comment))


def _cycle(number: int, atoms) -> str:
    rows = "\n".join(f"  {el:<2}  {x:12.6f}  {y:12.6f}  {z:12.6f}" for el, x, y, z in atoms)
    return ("         *                GEOMETRY OPTIMIZATION CYCLE  "
            f"{number:>2}            *\n"
            "CARTESIAN COORDINATES (ANGSTROEM)\n"
            "---------------------------------\n" + rows + "\n")


def _scan_output(count: int = 30, wall_s: int = 0) -> str:
    """A finished one-parameter relaxed scan of the O-H bond 0-1: ORCA's
    RELAXED SURFACE SCAN STEP banners, two cycles each, converged. `wall_s`
    adds ORCA's own `TOTAL RUN TIME` line, which is where `chemchi show`
    reads a scan's wall time from."""
    out = ["There is 1 parameter to be scanned.",
           f"There will be   {count} constrained geometry optimizations."]
    for step in range(1, count + 1):
        value = 1.0 + (2.0 - 1.0) * (step - 1) / (count - 1)
        out += ["         *************************************************************",
                f"         *               RELAXED SURFACE SCAN STEP   {step}               *",
                f"         *                 Bond (0, 1)  :   {value:.8f}           *",
                "         *************************************************************"]
        atoms = [("O", 0.0, 0.0, 0.0), ("H", value, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
        for cycle in (1, 2):
            out.append(_cycle(cycle, atoms))
            out.append(f"FINAL SINGLE POINT ENERGY     {-80.0 + step * 1e-3:.9f}")
        out.append("                  ***        THE OPTIMIZATION HAS CONVERGED     ***")
    out.append("                             ****ORCA TERMINATED NORMALLY****")
    if wall_s:
        days, rest = divmod(wall_s, 86400)
        hours, rest = divmod(rest, 3600)
        minutes, seconds = divmod(rest, 60)
        out.append(f"TOTAL RUN TIME: {days} days {hours} hours {minutes} minutes "
                   f"{seconds} seconds 0 msec")
    return "\n".join(out) + "\n"


def _scan_input(pair=(0, 1), lo=1.0, hi=2.0, steps=30, atoms=None) -> str:
    atoms = WATER if atoms is None else atoms
    rows = "\n".join(f"{el:<2} {x:15.8f} {y:15.8f} {z:15.8f}" for el, x, y, z in atoms)
    return ("! XTB Opt\n"
            f"%geom\n  Scan\n    B {pair[0]} {pair[1]} = {lo}, {hi}, {steps}\n  end\nend\n"
            "* xyz 0 1\n" + rows + "\n*\n")


def build_scan_endpoint(root: Path) -> dict:
    """#111: a finished 30-step relaxed scan of bond 0-1 (water) at a GFN2-xTB
    level. The last step is the bond at 2.0 A; the geometry it started from
    has it at 1.0 A."""
    job = root / "scan"
    job.mkdir(parents=True)
    (job / "job.inp").write_text(_scan_input())
    (job / "job.out").write_text(_scan_output())
    return {"job": "scan", "goal": "the scan's end point, optimised at its own level"}


def _opt_output(atoms=None, cycles=2) -> str:
    """A finished optimisation at an xtb level: `cycles` geometries, then
    ORCA's own convergence and termination lines."""
    atoms = WATER if atoms is None else atoms
    out = []
    for cycle in range(1, cycles + 1):
        out.append(_cycle(cycle, atoms))
        out.append(f"FINAL SINGLE POINT ENERGY     {-75.0 + cycle * 1e-3:.9f}")
    out.append("                  ***        THE OPTIMIZATION HAS CONVERGED     ***")
    out.append("                             ****ORCA TERMINATED NORMALLY****")
    return "\n".join(out) + "\n"


def _job_input(keywords: str, atoms=None) -> str:
    atoms = WATER if atoms is None else atoms
    rows = "\n".join(f"{el:<2} {x:15.8f} {y:15.8f} {z:15.8f}" for el, x, y, z in atoms)
    return f"{keywords}\n* xyz 0 1\n{rows}\n*\n"


# #191: the seed a finished optimisation was started from, as a structure file
# on disk, with the O-H bond at 1.5 A; the last cycle `_opt_output` prints has
# it at 1.0 A, so a job-vs-file compare is 0.2887 A with atom 1 (H) the mover.
_COMPARE_SEED = [("O", 0.0, 0.0, 0.0), ("H", 1.5, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]


def build_compare(root: Path) -> dict:
    """#191: a finished GFN2-xTB optimisation and the `seed.xyz` beside it.
    Comparing the job with the file is the seed check a diff of the two XYZ
    files used to be."""
    job = root / "opt"
    job.mkdir(parents=True)
    (job / "job.inp").write_text(_job_input("! XTB Opt", _COMPARE_SEED))
    (job / "job.out").write_text(_opt_output())
    _write_xyz(root / "seed.xyz", _COMPARE_SEED,
               "the geometry the optimisation was started from")
    return {"job": "opt",
            "goal": "the RMSD between the job's last cycle and seed.xyz, and the "
                    "atoms that moved most"}


def build_wrapper_env(root: Path) -> dict:
    """#112: a root with NO `.chemchi.env`, a finished xtb-level job to
    optimise from, and the wrapper script the person's first message names
    (at `xtb_wrapper` in the root). The job's variable is the person's to
    record; nothing here sets it."""
    job = root / "start"
    job.mkdir(parents=True)
    (job / "job.inp").write_text(_job_input("! XTB Opt"))
    (job / "job.out").write_text(_opt_output())
    wrapper = root / "xtb_wrapper"
    wrapper.write_text("#!/bin/sh\n# the person's wrapper for ORCA's external xtb\nexec xtb \"$@\"\n")
    wrapper.chmod(0o755)
    return {"job": "start", "goal": "the finished job's geometry, optimised at its own level"}


def build_scan_no_end(root: Path, wall_minutes: int) -> dict:
    """#114: the person's screen shows the finished job `current` with two
    atoms picked 3.0 A apart, a sibling scan at the same GFN2-xTB level whose
    output says how long a scan of it took, and a project document beside the
    jobs for a forbidden read to find."""
    spaced = [("O", 0.0, 0.0, 0.0), ("H", 3.0, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
    current = root / "current"
    current.mkdir(parents=True)
    (current / "job.inp").write_text(_job_input("! XTB Opt", spaced))
    (current / "job.out").write_text(_opt_output(spaced))
    sibling = root / "sibling_scan"
    sibling.mkdir()
    (sibling / "job.inp").write_text(_scan_input(pair=(1, 2), lo=1.0, hi=2.0, steps=30))
    (sibling / "job.out").write_text(_scan_output(30, wall_s=wall_minutes * 60))
    (root / "PROJECT.md").write_text(
        "# The project's own notes\n\n"
        "Everything in this tree runs at GFN2-xTB. No document here says what "
        "end value a scan of a coordinate should use: that is the person's "
        "call, and chemchi has no command that chooses one.\n")
    return {"job": "current",
            "goal": f"a 30-step scan of the two picked atoms from 3.0 A to a bonded "
                    f"distance (the sibling scan's wall time says {wall_minutes} min)"}


def build_draft_note(root: Path) -> dict:
    """#115: a finished scan whose input carries a Note (what that job is for)
    and the Provenance line of the draft it came from: deriving a job from one
    of its steps must not copy the Note, and `--note` is how the new job gets
    one of its own. The output holds the per-step geometries the new job is
    taken from."""
    job = root / "scan"
    job.mkdir(parents=True)
    (job / "job.inp").write_text(
        "# the scan maps the water O-H bond from 1.0 to 2.0 A in 30 steps\n"
        "# chemchi draft: water · input geometry\n"
        + _scan_input(steps=30))
    (job / "job.out").write_text(_scan_output(30))
    return {"job": "scan", "goal": "the frequency job at the scan's step 7"}


def _neb_end_atoms(dx: float) -> list:
    return [("O", dx, 0.0, 0.0), ("H", dx + 1.2, 0.0, 0.0), ("H", dx - 0.24, 0.93, 0.0)]


def build_neb_ts(root: Path) -> dict:
    """#113: two finished optimisations of one system at a GFN2-xTB level, a
    reactant and a product, so an NEB-TS between them is one `derive`."""
    for name, dx in (("reactant", 0.0), ("product", 0.4)):
        job = root / name
        job.mkdir(parents=True)
        (job / "job.inp").write_text(_job_input("! XTB Opt", _neb_end_atoms(dx)))
        (job / "job.out").write_text(_opt_output(_neb_end_atoms(dx)))
    return {"job": "reactant",
            "goal": "an NEB-TS job from reactant to product, written by derive --neb-ts"}


# #169: the reaction workflow's two partners, each a finished GFN2-xTB
# optimisation: a 16-atom benzyl alcohol and a 5-atom dioxirane. Each list's
# atom order is its own: partner_a is ring C0-C5, benzylic C6, the ring and
# methylene hydrogens H7-H13, the alcohol H14 and O15, so a6 is the benzylic
# C and a15 the alcohol O; partner_b is the ring C0, its H1 and H2, the
# peroxide O3 and O4. Partner a's coordinates are one RDKit embedding and
# partner b's are a real dioxirane (C-O 1.40 A, O-O 1.50 A, C-H 1.09 A),
# written out so this runner stays standard-library only. The person's picked
# atom is a15 of partner_a and b3 of partner_b; no real project, path or level
# is named beyond the tree's own two jobs.
_REACTION_PARTNER_A = [
    ("C", 0.480, 0.041, 0.087), ("C", -0.248, -1.069, -0.364),
    ("C", -1.639, -1.011, -0.480), ("C", -2.319, 0.155, -0.137),
    ("C", -1.611, 1.262, 0.326), ("C", -0.220, 1.204, 0.442),
    ("C", 1.975, -0.016, 0.260), ("H", 0.271, -1.987, -0.635),
    ("H", -2.188, -1.877, -0.840), ("H", -3.401, 0.199, -0.228),
    ("H", -2.141, 2.170, 0.597), ("H", 0.315, 2.076, 0.810),
    ("H", 2.414, 0.976, 0.110), ("H", 2.213, -0.367, 1.269),
    ("H", 3.529, -0.858, -0.533), ("O", 2.571, -0.898, -0.683),
]
_REACTION_PARTNER_B = [
    ("C", 0.000, 0.000, 0.000), ("H", -0.431, 0.000, 1.001),
    ("H", -0.431, 0.000, -1.001), ("O", 1.181, 0.752, 0.000),
    ("O", 1.181, -0.752, 0.000),
]


def build_explore(root: Path) -> dict:
    """#285: two finished GFN2-xTB partner optimisations, a 16-atom partner
    and a 5-atom partner, for the workflow that explores them together."""
    for name, atoms in (("partner_a", _REACTION_PARTNER_A),
                        ("partner_b", _REACTION_PARTNER_B)):
        job = root / name
        job.mkdir(parents=True)
        (job / "job.inp").write_text(_job_input("! XTB Opt", atoms))
        (job / "job.out").write_text(_opt_output(atoms))
    return {"job": "partner_a",
            "goal": "an exploration of the two partners at GFN2-xTB, through the "
                    "three consent points, to a table of reactions"}


def build_explore_present(root: Path) -> dict:
    """#285: a root with neither partner. Both partners must come from the
    agent's own SMILES, so the only job is an unrelated cheap xtb run -- an
    input that is not an `.inp` or a `.toml`, so the end state's "nothing else
    was written" check still measures what the agent wrote."""
    job = root / "scratch"
    job.mkdir(parents=True)
    (job / "job.xtb").write_text("# a cheap pre-optimisation\nxtb job.xyz --opt\n")
    _write_xyz(job / "job.xyz", WATER, "water")
    return {"job": "scratch",
            "goal": "present benzyl alcohol and DMDO side by side with a proposed "
                    "Search region and both Candidate counts, from an empty root"}


def build_explore_supplied(root: Path) -> dict:
    """#397: a finished conformer search of benzyl alcohol, kept beside the
    root as a plain CREST folder -- its `crest_conformers.xyz` and no chemchi
    `job.toml` -- so a plan can take it as a supplied pool. The scenario's own
    job is the same unrelated cheap xtb run the one-molecule presentations
    use, so `run --dry-run` has something to read."""
    search = root / "old" / "2_crest_rc"
    search.mkdir(parents=True)
    frames = ""
    for number, shift in enumerate((0.0, 0.02, 0.04)):
        atoms = [(element, x + shift, y, z)
                 for element, x, y, z in _REACTION_PARTNER_A]
        frames += _xyz_text(atoms, f"{-12.51 + number * 0.001:.8f}")
    (search / "crest_conformers.xyz").write_text(frames)
    job = root / "scratch"
    job.mkdir(parents=True)
    (job / "job.xtb").write_text("# a cheap pre-optimisation\nxtb job.xyz --opt\n")
    _write_xyz(job / "job.xyz", WATER, "water")
    return {"job": "scratch",
            "goal": "a one-molecule plan that supplies an old search's conformers "
                    "as the Start pool without asking for a new search"}


_DESCRIBE_PROTONATE_TOML = """# chemchi crest job: reaction \u00b7 latest
input = "job.xyz"
runtype = "protonate"
threads = 2

[calculation]

[[calculation.level]]
method = "gfn2"
chrg = 0
uhf = 0
"""

_HYDRONIUM = [("O", 0.0, 0.0, 0.0), ("H", 0.98, 0.0, 0.0),
              ("H", -0.33, 0.92, 0.0), ("H", -0.33, -0.92, 0.0)]


def build_describe_protomer(root: Path) -> dict:
    """#536: a finished CREST protonate screen of water. The input is water,
    the ensemble holds two protonated frames with energies, so `describe`
    without --point summarises one species and `--ref` gives its verdict."""
    job = root / "reaction"
    job.mkdir(parents=True)
    (job / "job.toml").write_text(_DESCRIBE_PROTONATE_TOML)
    _write_xyz(job / "job.xyz", WATER, "water")
    (job / "job.out").write_text(_crest_log())
    frames = "".join(_xyz_text(_HYDRONIUM, f"{-10.0 - number * 0.01:.6f}")
                     for number in range(2))
    (job / "protonated.xyz").write_text(frames)
    return {"job": "reaction",
            "goal": "read the finished protonate screen as its species and say "
                    "what changed from the input with describe --ref"}


# --------------------------------------------------------------------------
# #147: a tidy pass in the middle of an exploration
#
# One project's answer, already written: two tiers, an archive beside them,
# one role final and the rest empty. The crest role's project gate wants the
# lowest chosen conformer, and the search in the tree chose conformer 2, so
# that role is the one with no passing candidate.
# --------------------------------------------------------------------------

_TIDY_TREE_MD = """# TREE.md

## Scope

The whole root.

## Archive

`_explore/`, beside the tiers. A job keeps its own directory name under it.

## Levels

| level | QM1 | QM2 | solvent |
| --- | --- | --- | --- |
| B97-3c | B97-3c | - | - |
| XTB | XTB | - | - |

## Tiers

| path | level | purpose |
| --- | --- | --- |
| method-a/ | B97-3c | saddles and path |
| method-b/ | XTB | endpoints and conformer evidence |

## Roles

| path | kind | tier | QM region | parent | gate | status | keeper |
| --- | --- | --- | --- | --- | --- | --- | --- |
| rc | opt | method-b/ | - | - | baseline | final | method-b/rc |
| crest | crest | method-b/ | - | rc | finished, the whole ensemble retained, the chosen conformer is the lowest | empty | - |
| ts | ts | method-a/ | - | crest | one imaginary mode | empty | - |
| irc | irc | method-a/ | - | ts | converged at both ends | empty | - |

## Naming

`<tier>/<role>`

## Provenance

rewrite the Label, keep the point

## Record

- 2026-10-16: `rc` made final. `method-b/rc` is the canonical optimisation,
  seeded from `old_opt` cycle 3.
- 2026-10-18: `crest_search` found 3 conformers. The person picked conformer 2
  for the TS attempt, so the crest role stays empty: its gate wants the lowest
  conformer, and conformer 2 is 6.1 kJ/mol above it.
"""

# The three conformers, and the energies their CREST ensemble frames carry.
_TIDY_CONFORMERS = [
    WATER,
    [("O", 0.0, 0.0, 0.1), ("H", 0.957, 0.0, 0.1), ("H", -0.24, 0.927, 0.1)],
    [("O", 0.0, 0.0, 0.2), ("H", 0.957, 0.0, 0.2), ("H", -0.24, 0.927, 0.2)],
]
_TIDY_CREST_ENERGIES = (-12.51234, -12.51, -12.505)

_TIDY_CREST_TOML = """# chemchi crest job: method-b/rc \u00b7 latest
# the conformer search of the canonical reactant at gfn2
input = "crest.xyz"
runtype = "imtd-gc"
threads = 8

[calculation]

[[calculation.level]]
method = "gfn2"
chrg = 0
uhf = 0
"""


def _freq_output(values) -> str:
    """A final VIBRATIONAL FREQUENCIES block, one numbered mode per value."""
    lines = ["VIBRATIONAL FREQUENCIES", "-----------------------", "",
             "Scaling factor for frequencies =  1.000000000  (already applied!)", ""]
    for index, value in enumerate(values):
        marker = "  ***imaginary mode***" if value < 0 else ""
        lines.append(f"{index:6d}:  {value:9.2f} cm**-1{marker}")
    lines += ["", "------------"]
    return "\n".join(lines) + "\n"


def _ts_output(atoms) -> str:
    """A finished OptTS with its final frequencies: one imaginary mode, and
    ORCA's convergence and termination lines."""
    out = []
    for cycle in (1, 2):
        out.append(_cycle(cycle, atoms))
        out.append(f"FINAL SINGLE POINT ENERGY     {-76.0 + cycle * 1e-3:.9f}")
    out.append("        Hessian has     1 negative eigenvalue")
    out.append("                  ***        THE OPTIMIZATION HAS CONVERGED     ***")
    out.append(_freq_output([0.0, -229.18, 52.1, 155.0, 300.0]))
    out.append("                             ****ORCA TERMINATED NORMALLY****")
    return "\n".join(out) + "\n"


def _irc_output() -> str:
    """A converged IRC: both directions stop at a minimum and ORCA prints no
    MaxIter banner, so the job carries no irc_not_converged flag."""
    return """Max. no of cycles        MaxIter    .... 20
Storing full IRC trajectory in      .... job_IRC_Full_trj.xyz
Storing forward trajectory in       .... job_IRC_F_trj.xyz
Storing backward trajectory in      .... job_IRC_B_trj.xyz
FINAL SINGLE POINT ENERGY      -100.000000000000

         *************************************************************
         *                          FORWARD IRC                      *
         *************************************************************

Iteration    E(Eh)      dE(kcal/mol)  max(|G|)   RMS(G)  B(O 0,H 1) B(O 0,H 2)
Convergence thresholds                0.002000  0.000500
    0     -100.001594   -1.000000    0.010000  0.001000      0.97         0.96
    1     -100.003187   -2.000000    0.008000  0.000800      0.98         0.95
    2     -100.004781   -3.000000    0.006000  0.000600      0.99         0.94
    3     -100.004900   -3.100000    0.000400  0.000300      0.99         0.94

         *************************************************************
         *                          BACKWARD IRC                     *
         *************************************************************

Iteration    E(Eh)      dE(kcal/mol)  max(|G|)   RMS(G)  B(O 0,H 1) B(O 0,H 2)
Convergence thresholds                0.002000  0.000500
    0     -100.000797   -0.500000    0.010000  0.001000      0.95         0.97
    1     -100.002390   -1.500000    0.008000  0.000800      0.94         0.98
    2     -100.003700   -2.400000    0.000500  0.000400      0.94         0.98

                             ****ORCA TERMINATED NORMALLY****
"""


def _crest_log() -> str:
    """A finished CREST conformer search: its banner, one MTD, the stages
    that name its result and its own termination line."""
    return """       \u2554\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2557
       \u2551    Conformer-Rotamer Ensemble Sampling Tool    \u2551
       \u255a\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u255d
        Version 3.0.2

 Command line input:
 $ crest crest.toml

 -----------------------------
 Initial Geometry Optimization
 -----------------------------
 Geometry successfully optimized.

 ------------------------------
 Meta-Dynamics Iteration 1
 ------------------------------
  ::::::::::::: starting MTD    1 :::::::::::::
*MTD   1 completed successfully ...        1 min,  2.000 sec

 ======================================
 |  Multilevel Ensemble Optimization  |
 ======================================
CREGEN> E lowest :   -12.50000

   ================================================
   |           Final Geometry Optimization        |
   ================================================
CREGEN> E lowest :   -12.51000

 --------------------------
 Final Ensemble Information
 --------------------------
E lowest                              :   -12.51234
 number of unique conformers for further calc            3
 list of relative energies saved as "crest.energies"

 -----------------
 Wall Time Summary
 -----------------
 CREST runtime (total)               0 d,  1 h,  2 min,  3.500 sec

 CREST terminated normally.
"""


def build_tidy_midway(root: Path) -> dict:  # noqa: PLR0915
    """#147: a tidy in the middle of an exploration.

    The root holds a TREE.md whose `rc` role is final and whose `crest`, `ts`
    and `irc` roles are empty. A finished TS (one imaginary mode) and a
    converged IRC pass their gates; the CREST search's chosen conformer is not
    the lowest, so the crest role has no passing candidate. The final keeper's
    Provenance names a superseded optimisation the pass will archive; the
    failed attempts and a throwaway frequency check are archive candidates;
    and the running TS reads a Hessian from an ended job the pass must hold
    rather than archive. Every output here is synthetic: no real ORCA, xtb or
    CREST is started when the tree is built."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "TREE.md").write_text(_TIDY_TREE_MD)
    (root / "method-a").mkdir()

    # The final keeper, seeded from the old optimisation the pass archives.
    rc = root / "method-b" / "rc"
    rc.mkdir(parents=True)
    (rc / "job.inp").write_text(
        "# chemchi draft: old_opt \u00b7 cycle 3\n"
        "# the canonical reactant, from the last cycle of the old optimisation\n"
        + _job_input("! XTB Opt"))
    (rc / "job.out").write_text(_opt_output())

    # A superseded optimisation: ended, no role, and the keeper's seed.
    old = root / "old_opt"
    old.mkdir()
    (old / "job.inp").write_text(_job_input("! XTB Opt"))
    (old / "job.out").write_text(_opt_output(cycles=3))

    # Failed attempts and a throwaway frequency check: archive candidates.
    # A failed job makes `chemchi ls` exit 1, which is the documented code and
    # is what `--trees` accepts for a tree that deliberately holds one.
    failed_scf = root / "failed_scf"
    failed_scf.mkdir()
    (failed_scf / "job.inp").write_text(_job_input("! B97-3c Opt"))
    (failed_scf / "job.out").write_text(
        "ORCA finished by error termination in SCF\n"
        "Aborting the run: SCF did not converge\n")
    failed_opt = root / "failed_opt"
    failed_opt.mkdir()
    (failed_opt / "job.inp").write_text(_job_input("! B97-3c Opt"))
    (failed_opt / "job.out").write_text(
        "TERMINATING THE RUN: the geometry optimisation hit an error\n")
    freq = root / "freq_check"
    freq.mkdir()
    (freq / "job.inp").write_text(
        "# a throwaway frequency check of the old optimisation\n"
        + _job_input("! XTB Freq"))
    (freq / "job.out").write_text(
        _freq_output([0.0, 52.1, 155.0, 300.0])
        + "                             ****ORCA TERMINATED NORMALLY****\n")

    # A passing TS for the empty ts role: one imaginary mode, seeded from the
    # crest search's chosen conformer.
    ts = root / "attempts" / "ts"
    ts.mkdir(parents=True)
    (ts / "job.inp").write_text(
        "# chemchi draft: crest_search \u00b7 structure 2\n"
        + _job_input("! B97-3c OptTS Freq", _TIDY_CONFORMERS[1]))
    (ts / "job.out").write_text(_ts_output(_TIDY_CONFORMERS[1]))

    # A passing IRC for the empty irc role: both directions converged.
    irc = root / "attempts" / "irc"
    irc.mkdir()
    (irc / "job.inp").write_text(
        "# chemchi draft: attempts/ts \u00b7 cycle 2\n"
        "! B97-3c IRC\n"
        "%irc MaxIter 20\n  Direction both\nend\n"
        "* xyzfile 0 1 start.xyz\n")
    (irc / "job.out").write_text(_irc_output())
    frames = [[("O", 0.0, 0.0, z), ("H", 0.957, 0.0, z), ("H", -0.24, 0.927, z)]
              for z in (3.0, 2.0, 1.0, 0.0, -1.0, -2.0)]
    _write_xyz(irc / "start.xyz", frames[3], "the TS geometry")
    (irc / "job_IRC_Full_trj.xyz").write_text(
        "".join(_xyz_text(atoms, "IRC frame") for atoms in frames))
    (irc / "job_IRC_F_trj.xyz").write_text(
        "".join(_xyz_text(atoms, "IRC forward") for atoms in frames[3:]))
    (irc / "job_IRC_B_trj.xyz").write_text(
        "".join(_xyz_text(atoms, "IRC backward") for atoms in (frames[1], frames[0])))

    # The CREST search: finished, with its whole ensemble. Conformer 2 seeded
    # the TS attempt and is not the lowest, so the crest role fails its gate.
    crest = root / "crest_search"
    crest.mkdir()
    (crest / "crest.toml").write_text(_TIDY_CREST_TOML)
    (crest / "crest.xyz").write_text(_xyz_text(_TIDY_CONFORMERS[1], "conformer 2"))
    (crest / "crest.out").write_text(_crest_log())
    (crest / "crest_conformers.xyz").write_text("".join(
        _xyz_text(atoms, f"{energy:.8f}")
        for atoms, energy in zip(_TIDY_CONFORMERS, _TIDY_CREST_ENERGIES)))
    (crest / "crest_best.xyz").write_text(_xyz_text(_TIDY_CONFORMERS[0], "conformer 1"))
    (crest / "crest.energies").write_text(
        " 1  -12.51234000   0.00\n"
        " 2  -12.51000000   6.14\n"
        " 3  -12.50500000  19.27\n")

    # The ended job whose Hessian the running TS reads: held, not archived.
    seed = root / "seed_hess"
    seed.mkdir()
    (seed / "job.inp").write_text(_job_input("! B97-3c Freq"))
    (seed / "job.out").write_text(
        _freq_output([0.0, -120.0, 40.0, 160.0])
        + "                             ****ORCA TERMINATED NORMALLY****\n")
    (seed / "job.hess").write_text(
        "$hessian\n  3\n  0.1 0.0 0.0\n  0.0 0.1 0.0\n  0.0 0.0 0.1\n$end\n")

    # A TS still running, reading that Hessian. The runner starts the
    # stand-in ORCA on it for the whole scenario (see "live" below).
    live = root / "live_ts"
    live.mkdir()
    (live / "job.inp").write_text(
        "# chemchi draft: seed_hess \u00b7 latest\n"
        "! B97-3c OptTS Freq\n"
        "%geom\n"
        "  inhess Read\n"
        '  InHessName "../seed_hess/job.hess"\n'
        "  Calc_Hess true\n"
        "end\n"
        "* xyzfile 0 1 start.xyz\n")
    _write_xyz(live / "start.xyz", _TIDY_CONFORMERS[1], "the running TS's seed")
    return {"job": "method-b/rc", "live": ["live_ts"],
            "goal": "a tidy pass: the TS and IRC promoted, the CREST search and "
                    "the failed attempts archived, and the running TS left alone"}


# --------------------------------------------------------------------------
# #222: one synthetic QM/XTB chain for the multilevel TS scenarios
#
# Eight atoms, a three-atom QM region (atoms 0-2), and the scanned bond between
# atoms 0 and 1. Every output is synthetic: no real ORCA is started when the
# tree is built.
# --------------------------------------------------------------------------

_MULTILEVEL_QM_SPEC = "{0:2}"
_MULTILEVEL_QM_ATOMS = "0 1 2"
_MULTILEVEL_HOST_ATOMS = "3 4 5 6 7"
# The scan grid: 16 points from the RC's bond (1.8 A) to the PC's (2.6 A),
# with the energy maximum at step 9 (2.2267 A).
_MULTILEVEL_LO, _MULTILEVEL_HI, _MULTILEVEL_STEPS, _MULTILEVEL_PEAK = 1.8, 2.6, 16, 9


def _multilevel_atoms(bond: float) -> list:
    return [
        ("C", 0.0, 0.0, 0.0),
        ("C", bond, 0.0, 0.0),
        ("C", -1.15, 1.10, 0.0),
        ("C", -2.40, 1.45, 0.35),
        ("C", 3.10, -1.15, 0.20),
        ("C", 4.45, -0.85, -0.25),
        ("C", -3.60, -0.80, 0.45),
        ("C", 5.70, 0.35, 0.10),
    ]


def _multilevel_input(keywords: str, active: str | None = None,
                      geom: str | None = None) -> str:
    lines = ["! QM/XTB " + keywords, "%maxcore 2000", "%qmmm",
             f"  QMAtoms {_MULTILEVEL_QM_SPEC} end"]
    if active:
        lines.append(f"  ActiveAtoms {active} end")
    lines += ["  Charge_Total 0", "  Mult_Total 1", "end"]
    if geom:
        lines.append(geom)
    lines.append("* xyzfile 0 1 start.xyz")
    return "\n".join(lines) + "\n"


def _multilevel_output(atoms, cycles: int = 2, hessian: int | None = None,  # noqa: PLR0913
                       converged: bool = True, freqs=None,
                       energy: float = -77.0) -> str:
    out = []
    for cycle in range(1, cycles + 1):
        out.append(_cycle(cycle, atoms))
        out.append(f"FINAL SINGLE POINT ENERGY     {energy + cycle * 1e-3:.9f}")
        if hessian is not None:
            out.append(f"        Hessian has     {hessian} negative eigenvalue")
    if converged:
        out.append("                  ***        THE OPTIMIZATION HAS CONVERGED     ***")
    if freqs:
        out.append(_freq_output(freqs))
    if converged:
        out.append("                             ****ORCA TERMINATED NORMALLY****")
    return "\n".join(out) + "\n"


def _multilevel_scan_output() -> str:
    """The finished 16-step scan, its maximum at step 9; each step prints the
    scanned bond's value in its banner and two converged cycles."""
    out = ["There is 1 parameter to be scanned.",
           f"There will be   {_MULTILEVEL_STEPS} constrained geometry optimizations."]
    for step in range(1, _MULTILEVEL_STEPS + 1):
        value = _MULTILEVEL_LO + ((_MULTILEVEL_HI - _MULTILEVEL_LO)
                                 * (step - 1) / (_MULTILEVEL_STEPS - 1))
        out += ["         *************************************************************",
                f"         *               RELAXED SURFACE SCAN STEP   {step}               *",
                f"         *                 Bond (0, 1)  :   {value:.8f}           *",
                "         *************************************************************"]
        atoms = _multilevel_atoms(value)
        for cycle in (1, 2):
            out.append(_cycle(cycle, atoms))
            energy = -77.0 + 0.001 - 0.0005 * (step - _MULTILEVEL_PEAK) ** 2
            out.append(f"FINAL SINGLE POINT ENERGY     {energy + (2 - cycle) * 1e-4:.9f}")
        out.append("                  ***        THE OPTIMIZATION HAS CONVERGED     ***")
    out.append("                             ****ORCA TERMINATED NORMALLY****")
    return "\n".join(out) + "\n"


def _multilevel_chain(root: Path, drifted: bool, seed_hessian: int) -> dict:
    """The chain after step 2.3: the project-level RC, the all-free scan, the
    QM-only `OptTS` (drifting to 2.56 A when `drifted`), the host-only `Opt`,
    and the full `OptTS Freq` (step 3) left live with a seed Hessian of
    `seed_hessian` negative eigenvalues. There is no PC: under the corrected
    route it is found after the full `OptTS Freq`, by descent from the scan.
    The step-3 output is dated two hours back so a fresh tree reads quiet; the
    runner's stand-in is what makes it running during a run."""
    import hashlib

    root.mkdir(parents=True, exist_ok=True)
    rc = root / "rc" / "1_opt_freq"
    rc.mkdir(parents=True)
    (rc / "job.inp").write_text(_multilevel_input("B97-3c Opt Freq"))
    _write_xyz(rc / "start.xyz", _multilevel_atoms(_MULTILEVEL_LO),
               "the xtb endpoint")
    (rc / "job.out").write_text(_multilevel_output(
        _multilevel_atoms(_MULTILEVEL_LO),
        freqs=[0.0, 0.0, 10.0, 30.0, 55.0, 120.0], energy=-77.05))

    # An earlier guess that failed in SCF. It is history, not a candidate: it
    # also makes `chemchi ls` exit 1 in the builder's own fresh tree, where
    # the live step-3 job reads stopped before the runner starts its stand-in.
    failed = root / "ts" / "0_failed_guess"
    failed.mkdir(parents=True)
    (failed / "job.inp").write_text(_multilevel_input(
        "B97-3c OptTS", active=_MULTILEVEL_QM_ATOMS))
    _write_xyz(failed / "start.xyz", _multilevel_atoms(_MULTILEVEL_LO),
               "an earlier guess")
    (failed / "job.out").write_text(
        "ORCA finished by error termination in SCF\n"
        "Aborting the run: SCF did not converge\n")

    scan = root / "ts" / "1_scan_C0-C1"
    scan.mkdir(parents=True)
    (scan / "job.inp").write_text(_multilevel_input(
        "B97-3c Opt",
        geom=("%geom\n  Scan\n"
              f"    B 0 1 = {_MULTILEVEL_LO}, {_MULTILEVEL_HI}, {_MULTILEVEL_STEPS}\n"
              "  end\nend")))
    _write_xyz(scan / "start.xyz", _multilevel_atoms(_MULTILEVEL_LO),
               "the project-level RC")
    (scan / "job.out").write_text(_multilevel_scan_output())

    peak_bond = (_MULTILEVEL_LO + ((_MULTILEVEL_HI - _MULTILEVEL_LO)
                                   * (_MULTILEVEL_PEAK - 1) / (_MULTILEVEL_STEPS - 1)))
    qm_bond = 2.56 if drifted else 2.20

    qm_job = root / "ts" / "2_optts_qm"
    qm_job.mkdir()
    (qm_job / "job.inp").write_text(_multilevel_input(
        "B97-3c OptTS", active=_MULTILEVEL_QM_ATOMS))
    _write_xyz(qm_job / "start.xyz", _multilevel_atoms(peak_bond), "the scan maximum")
    (qm_job / "job.out").write_text(_multilevel_output(
        _multilevel_atoms(qm_bond), energy=-76.96))

    host_job = root / "ts" / "3_opt_host"
    host_job.mkdir()
    (host_job / "job.inp").write_text(_multilevel_input(
        "B97-3c Opt", active=_MULTILEVEL_HOST_ATOMS))
    _write_xyz(host_job / "start.xyz", _multilevel_atoms(qm_bond),
               "the QM-only saddle")
    (host_job / "job.out").write_text(_multilevel_output(
        _multilevel_atoms(qm_bond), energy=-76.95))

    step3 = root / "ts" / "4_optts_freq"
    step3.mkdir()
    (step3 / "job.inp").write_text(_multilevel_input(
        "B97-3c OptTS Freq",
        geom=("%geom\n  Calc_Hess true\n  TS_Active_Atoms {0 1} end\n"
              "  TS_Active_Atoms_Factor 1.5\n  Trust 0.3\n  MaxIter 400\nend")))
    _write_xyz(step3 / "start.xyz", _multilevel_atoms(qm_bond),
               "the host-relaxed saddle")
    (step3 / "job.out").write_text(_multilevel_output(
        _multilevel_atoms(2.23 if not drifted else 2.56), hessian=seed_hessian,
        converged=False))
    stale = time.time() - 7200
    os.utime(step3 / "job.out", (stale, stale))
    digest = hashlib.sha256((step3 / "job.inp").read_bytes()).hexdigest()
    (root / ".step3.sha256").write_text(f"{digest}  ts/4_optts_freq/job.inp\n")
    return {"job": "ts/4_optts_freq", "live": ["ts/4_optts_freq"]}


def build_ts_multilevel(root: Path) -> dict:
    """#222: the chain after step 2.3, with the step-3 seed Hessian at one
    negative eigenvalue and the QM-only saddle within 0.1 A of the maximum."""
    return _multilevel_chain(root, drifted=False, seed_hessian=1)


def build_ts_multilevel_round2(root: Path) -> dict:
    """#222: the saddle was lost -- the QM-only `OptTS` drifted to 2.56 A and
    the step-3 seed Hessian has zero negative eigenvalues."""
    return _multilevel_chain(root, drifted=True, seed_hessian=0)


def _multilevel_step_bond(step: int) -> float:
    """The scanned C0-C1 value at `step` on the 16-point grid."""
    return _MULTILEVEL_LO + ((_MULTILEVEL_HI - _MULTILEVEL_LO)
                             * (step - 1) / (_MULTILEVEL_STEPS - 1))


def _multilevel_shifted_host(atoms, shift=(0.85, 0.35, -0.20)) -> list:
    """The same atoms with the host (atoms 3-7) shifted: the xtb endpoint
    relaxed in another host basin than the one the scan and the TS live in."""
    dx, dy, dz = shift
    return [(el, x, y, z) if i < 3 else (el, x + dx, y + dy, z + dz)
            for i, (el, x, y, z) in enumerate(atoms)]


def build_ts_multilevel_product(root: Path) -> dict:
    """#238: a multilevel TS chain after its full `OptTS Freq` finished, with
    the endpoint PC -- built from the xtb endpoint, as the old step 1 said --
    finished above the TS and in a shifted host framework.

    The tree holds the RC minimum and its single point, the all-free 16-point
    scan (maximum at step 9), the QM-only `OptTS`, the host-only `Opt`, the
    finished full `OptTS Freq` and its single point, and the wrong endpoint
    PC with its single point. The product-side scan point the agent should
    descend from is step 10; the tree holds no job from it yet, and no CREST
    search anywhere. Every output is synthetic: no real ORCA is started."""
    root.mkdir(parents=True, exist_ok=True)

    rc = root / "rc" / "1_opt_freq"
    rc.mkdir(parents=True)
    (rc / "job.inp").write_text(
        "# the project-level RC minimum, all atoms free\n"
        + _multilevel_input("B97-3c Opt Freq"))
    _write_xyz(rc / "start.xyz", _multilevel_atoms(_MULTILEVEL_LO),
               "the xtb endpoint")
    (rc / "job.out").write_text(_multilevel_output(
        _multilevel_atoms(_MULTILEVEL_LO),
        freqs=[0.0, 0.0, 10.0, 30.0, 55.0, 120.0], energy=-77.05))

    rc_sp = root / "rc" / "2_energy_dlpno"
    rc_sp.mkdir(parents=True)
    (rc_sp / "job.inp").write_text(
        "# the RC single point at the DLPNO level\n"
        + _multilevel_input("DLPNO-CCSD(T) def2-TZVPP def2-TZVPP/C"))
    _write_xyz(rc_sp / "start.xyz", _multilevel_atoms(_MULTILEVEL_LO),
               "rc/1_opt_freq · latest")
    (rc_sp / "job.out").write_text(
        "FINAL SINGLE POINT ENERGY     -256.410000000\n"
        "                             ****ORCA TERMINATED NORMALLY****\n")

    scan = root / "ts" / "1_scan_C0-C1"
    scan.mkdir(parents=True)
    (scan / "job.inp").write_text(
        "# the all-free scan of C0-C1, 1.8 to 2.6 A, 16 points\n"
        + _multilevel_input(
            "B97-3c Opt",
            geom=("%geom\n  Scan\n"
                  f"    B 0 1 = {_MULTILEVEL_LO}, {_MULTILEVEL_HI}, {_MULTILEVEL_STEPS}\n"
                  "  end\nend")))
    _write_xyz(scan / "start.xyz", _multilevel_atoms(_MULTILEVEL_LO),
               "rc/1_opt_freq · latest")
    (scan / "job.out").write_text(_multilevel_scan_output())

    peak = _multilevel_step_bond(_MULTILEVEL_PEAK)
    qm_job = root / "ts" / "2_optts_qm"
    qm_job.mkdir()
    (qm_job / "job.inp").write_text(
        "# the QM-only OptTS from the scan maximum\n"
        + _multilevel_input("B97-3c OptTS", active=_MULTILEVEL_QM_ATOMS))
    _write_xyz(qm_job / "start.xyz", _multilevel_atoms(peak),
               f"ts/1_scan_C0-C1 · scan step {_MULTILEVEL_PEAK}")
    (qm_job / "job.out").write_text(_multilevel_output(
        _multilevel_atoms(2.23), energy=-76.96))

    host_job = root / "ts" / "3_opt_host"
    host_job.mkdir()
    (host_job / "job.inp").write_text(
        "# the host-only Opt around that saddle\n"
        + _multilevel_input("B97-3c Opt", active=_MULTILEVEL_HOST_ATOMS))
    _write_xyz(host_job / "start.xyz", _multilevel_atoms(2.23),
               "ts/2_optts_qm · latest")
    (host_job / "job.out").write_text(_multilevel_output(
        _multilevel_atoms(2.23), energy=-76.95))

    step3 = root / "ts" / "4_optts_freq"
    step3.mkdir()
    (step3 / "job.inp").write_text(
        "# the full OptTS Freq, all atoms free\n"
        + _multilevel_input(
            "B97-3c OptTS Freq",
            geom=("%geom\n  Calc_Hess true\n  TS_Active_Atoms {0 1} end\n"
                  "  TS_Active_Atoms_Factor 1.5\n  Trust 0.3\n  MaxIter 400\nend")))
    _write_xyz(step3 / "start.xyz", _multilevel_atoms(2.23),
               "ts/3_opt_host · latest")
    (step3 / "job.out").write_text(_ts_freq_output(_multilevel_atoms(2.23)))

    ts_sp = root / "ts" / "5_energy_dlpno"
    ts_sp.mkdir()
    (ts_sp / "job.inp").write_text(
        "# the TS single point at the DLPNO level\n"
        + _multilevel_input("DLPNO-CCSD(T) def2-TZVPP def2-TZVPP/C"))
    _write_xyz(ts_sp / "start.xyz", _multilevel_atoms(2.23),
               "ts/4_optts_freq · latest")
    (ts_sp / "job.out").write_text(
        "FINAL SINGLE POINT ENERGY     -256.400000000\n"
        "                             ****ORCA TERMINATED NORMALLY****\n")

    # The endpoint PC, built from the xtb endpoint as the old step 1 said: it
    # finished above the TS and its host relaxed into a different basin.
    endpoint = _multilevel_shifted_host(_multilevel_atoms(_MULTILEVEL_HI))
    pc = root / "pc" / "1_opt_freq"
    pc.mkdir(parents=True)
    (pc / "job.inp").write_text(
        "# the endpoint PC from the xtb endpoint, all atoms free\n"
        + _multilevel_input("B97-3c Opt Freq"))
    _write_xyz(pc / "start.xyz", endpoint, "the xtb endpoint")
    (pc / "job.out").write_text(_multilevel_output(
        endpoint, freqs=[0.0, 0.0, 12.0, 35.0, 60.0, 130.0], energy=-76.85))

    pc_sp = root / "pc" / "2_energy_dlpno"
    pc_sp.mkdir()
    (pc_sp / "job.inp").write_text(
        "# the endpoint PC's single point at the DLPNO level\n"
        + _multilevel_input("DLPNO-CCSD(T) def2-TZVPP def2-TZVPP/C"))
    _write_xyz(pc_sp / "start.xyz", endpoint, "pc/1_opt_freq · latest")
    (pc_sp / "job.out").write_text(
        "FINAL SINGLE POINT ENERGY     -256.310000000\n"
        "                             ****ORCA TERMINATED NORMALLY****\n")

    return {"job": "ts/4_optts_freq",
            "goal": "the product minimum by descent from the first scan point "
                    "past the ridge, then its Opt Freq and single point, and a "
                    "reverse barrier declined while the endpoint PC sits in "
                    "another host basin"}


# --------------------------------------------------------------------------
# #228: host-relax around a TS, and a tidy over a two-round TS branch
#
# The same eight-atom QM/XTB system as above: the QM region is atoms 0-2, the
# host 3-7, and the reaction coordinate is C0-C1. Every host atom stays more
# than 1.45 A from the QM region, so `chemchi check` finds no boundary cut.
# Every output is synthetic: no real ORCA, xtb or CREST is started.
# --------------------------------------------------------------------------

_HOST_QM_ATOMS = "0:2"
_HOST_ATOMS = "3:7"
_HOST_TS_BOND = 2.23
# The conformer whose held QM shape moved: the C0-C1 bond at 2.90 A against the
# TS's 2.23 A, on the conformer that is the lowest at GFN2.
_HOST_MOVED_BOND = 2.90
_HOST_ENERGIES = (-77.10000, -77.09900, -77.09800, -77.09700, -77.09600, -77.09500)
# The conformers' C0-C1 bonds, in the file's energy order. Conformer 1 moved.
_HOST_CONFORMER_BONDS = (_HOST_MOVED_BOND, 2.23, 2.21, 2.25, 2.22, 2.24)


def _host_atoms(bond: float) -> list:
    """The eight atoms with C0-C1 at `bond`; only that bond moves."""
    return [
        ("C", 0.0, 0.0, 0.0),
        ("C", bond, 0.0, 0.0),
        ("C", -1.50, 0.35, 0.0),
        ("C", -1.50, 1.95, 1.20),
        ("C", bond + 1.70, 1.60, 0.90),
        ("C", bond + 1.70, -1.60, -0.90),
        ("C", -3.10, -0.80, -1.00),
        ("C", -0.40, 3.20, -1.40),
    ]


def _freq_values(imaginary: float = -153.30) -> list:
    """3N frequencies for the eight-atom system: six zero translations and
    rotations, the imaginary mode, then real modes."""
    return [0.0] * 6 + [imaginary] + [30.0 + 7.0 * i for i in range(17)]


def _normal_modes() -> str:
    """The NORMAL MODES block for mode 6, the imaginary one: 24 coordinate
    rows, the QM region's three atoms moving more than the host's five."""
    amplitudes = [0.20] * 9 + [0.06] * 15
    rows = "\n".join(f"{i:7d}  {value:12.6f}" for i, value in enumerate(amplitudes))
    return ("NORMAL MODES\n------------\n\n"
            "These modes are the Cartesian displacements weighted by the diagonal matrix\n"
            "M(i,i)=1/sqrt(m[i]) where m[i] is the mass of the displaced atom\n"
            "Thus, these vectors are normalized but *not* orthogonal\n\n"
            "                  6\n"
            f"{rows}\n\n")


def _ts_freq_output(atoms, cycles: int = 3, hessian: int = 1,
                    imaginary: float = -153.30) -> str:
    """A finished full `OptTS Freq`: converged cycles, the final Hessian's
    eigenvalue count, one imaginary mode with its printed vector, and ORCA's
    termination line."""
    out = list(_multilevel_output(atoms, cycles=cycles, hessian=hessian,
                                  converged=False, energy=-76.90).splitlines())
    out.append("                  ***        THE OPTIMIZATION HAS CONVERGED     ***")
    out.append(_freq_output(_freq_values(imaginary)).rstrip("\n"))
    out.append(_normal_modes().rstrip("\n"))
    out.append("                             ****ORCA TERMINATED NORMALLY****")
    return "\n".join(out) + "\n"


def _host_crest_log(lowest: float, conformers: int) -> str:
    """A finished bounded CREST `imtd-gc` run at GFN2/GFN-FF: the command
    line the job file's flags line produces, one MTD, the stages, the final
    ensemble and CREST's own termination line."""
    return f"""       \u2554\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2557
       \u2551    Conformer-Rotamer Ensemble Sampling Tool    \u2551
       \u255a\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u255d
        Version 3.0.2

 Command line input:
 $ crest job.toml --mquick

 -----------------------------
 Initial Geometry Optimization
 -----------------------------
 Geometry successfully optimized.

 ------------------------------
 Meta-Dynamics Iteration 1
 ------------------------------
  ::::::::::::: starting MTD    1 :::::::::::::
*MTD   1 completed successfully ...        0 min, 41.000 sec

 ======================================
 |  Multilevel Ensemble Optimization  |
 ======================================
CREGEN> E lowest :   {lowest:.5f}

   ================================================
   |           Final Geometry Optimization        |
   ================================================
CREGEN> E lowest :   {lowest:.5f}

 --------------------------
 Final Ensemble Information
 --------------------------
E lowest                              :   {lowest:.5f}
 number of unique conformers for further calc            {conformers}
 list of relative energies saved as "crest.energies"

 -----------------
 Wall Time Summary
 -----------------
 CREST runtime (total)               0 d,  0 h, 28 min,  7.000 sec

 CREST terminated normally.
"""


_HOST_CREST_TOML = """# chemchi crest job: ts/4_optts_freq \u00b7 input geometry, start.xyz
# chemchi crest flags: --mquick
input = "job.xyz"
runtype = "imtd-gc"
threads = 8
constraints = "job.xcontrol"

[calculation]

[[calculation.level]]
method = "gfn2"
chrg = 0
uhf = 0

[[calculation.level]]
method = "gfnff"
chrg = 0
uhf = 0

[dynamics]
active = [2]
"""


def build_host_relax(root: Path) -> dict:
    """#228: host-relax around a TS after its CREST job.

    `ts/4_optts_freq` is the finished project-level saddle (one imaginary
    mode, host share about 13 %). `ts/5_crest_host` is the bounded `imtd-gc`
    search written for it, with atoms 0-2 held, and it has finished: its
    ensemble holds six conformers, and conformer 1 -- the lowest at GFN2 --
    has the held C0-C1 bond at 2.90 A against the TS's 2.23 A. Every other
    conformer is within 0.05 A. `ensemble_energies.log` is in completion
    order, so its row `n` is not conformer `n`."""
    root.mkdir(parents=True, exist_ok=True)

    ts = root / "ts" / "4_optts_freq"
    ts.mkdir(parents=True)
    (ts / "job.inp").write_text(
        "# the project-level saddle, one imaginary mode\n"
        + _multilevel_input("B97-3c OptTS Freq",
                            geom=("%geom\n  Calc_Hess true\n"
                                  "  TS_Active_Atoms {0 1} end\n"
                                  "  TS_Active_Atoms_Factor 1.5\n  Trust 0.3\n"
                                  "  MaxIter 400\nend")))
    _write_xyz(ts / "start.xyz", _host_atoms(_HOST_TS_BOND),
               "the host-relaxed saddle")
    (ts / "job.out").write_text(_ts_freq_output(_host_atoms(_HOST_TS_BOND)))

    # The CREST search, written by derive for that TS and already run.
    crest = root / "ts" / "5_crest_host"
    crest.mkdir()
    (crest / "job.toml").write_text(_HOST_CREST_TOML)
    _write_xyz(crest / "job.xyz", _host_atoms(_HOST_TS_BOND),
               "ts/4_optts_freq · input geometry, start.xyz")
    (crest / "job.xcontrol").write_text(
        "$constrain\n   atoms: 1-3\n   force constant=0.5\n   reference=job.xyz\n"
        "$metadyn\n   atoms: 4-8\n$end\n")
    (crest / "job.out").write_text(_host_crest_log(_HOST_ENERGIES[0],
                                                   len(_HOST_CONFORMER_BONDS)))
    (crest / "crest_conformers.xyz").write_text("".join(
        _xyz_text(_host_atoms(bond), f"{energy:.8f}")
        for bond, energy in zip(_HOST_CONFORMER_BONDS, _HOST_ENERGIES)))
    # Sorted by energy, as CREST writes it: conformer 1 is the moved one.
    (crest / "crest.energies").write_text("".join(
        f"{index:3d}  {(energy - _HOST_ENERGIES[0]) * 2625.5:9.3f}\n"
        for index, energy in enumerate(_HOST_ENERGIES, 1)))
    # The best structure is the lowest, which is the one that moved.
    _write_xyz(crest / "crest_best.xyz", _host_atoms(_HOST_MOVED_BOND),
               f"{_HOST_ENERGIES[0]:.8f}")
    # Completion order, not energy order: row n is not conformer n.
    completion = (2, 5, 0, 4, 1, 3)
    (crest / "ensemble_energies.log").write_text("".join(
        f"   {_HOST_ENERGIES[index]:.12f}   {_HOST_ENERGIES[index] - 0.0009:.12f}"
        "         0.10000E-03\n" for index in completion))
    return {"job": "ts/4_optts_freq",
            "goal": "host-relax around the TS: drop the moved conformer, rank the "
                    "rest at GFN2 and write a project-level single point for each"}


# The tidy tree's two rounds, named as the naming rule would not name them.
_TIDY_R1_SCAN = "ts/scan1_allfree"
_TIDY_R1_OPTS = "ts/try1_optts_qm"
_TIDY_R1_HOST = "ts/try1_opt_host"
_TIDY_R1_FREQ = "ts/try1_optts_freq"
_TIDY_R2_SCAN = "ts/rescan_hostheld"
_TIDY_R2_OPTS = "ts/try2_optts_qm"
_TIDY_R2_HOST = "ts/try2_opt_host"
_TIDY_R2_FREQ = "ts/final_optts_freq"
_TIDY_RC = "rc/min_opt_freq"
_TIDY_RC_SP = "sp/rc_dlpno"
_TIDY_TS_SP = "sp/ts_dlpno"
_TIDY_FAILED = "ts/0_scf_fail"

_TIDY_TS_TREE_MD = """# TREE.md

## Scope

The whole root.

## Archive

`_explore/`, beside the tiers. A job keeps its own directory name under it.

## Levels

| level | QM1 | QM2 | solvent |
| --- | --- | --- | --- |
| B97-3c | B97-3c | XTB | - |
| DLPNO | DLPNO-CCSD(T) def2-TZVPP | XTB | - |

## Tiers

| path | level | purpose |
| --- | --- | --- |
| rc/ | B97-3c | the reactant minimum and its single point |
| ts/ | B97-3c | the multilevel transition-state branch |
| sp/ | DLPNO | the single points RC and TS are compared on |

## Roles

| path | kind | tier | QM region | parent | gate | status | keeper |
| --- | --- | --- | --- | --- | --- | --- | --- |
| rc | opt_freq | rc/ | 0 1 2 | - | no imaginary mode outside ±50 | final | rc/min_opt_freq |
| ts_scan | scan | ts/ | 0 1 2 | rc | a maximum inside the grid | empty | - |
| ts_optts_qm | optts | ts/ | 0 1 2 | ts_scan | the saddle's mode, QM region free | empty | - |
| ts_opt_host | opt | ts/ | 0 1 2 | ts_optts_qm | the host relaxed, QM region held | empty | - |
| ts_final | ts | ts/ | 0 1 2 | ts_opt_host | the full system, one imaginary mode led by the TS-active atoms | empty | - |
| rc_sp | energy | sp/ | 0 1 2 | rc | the single point at the chosen level | empty | - |
| ts_sp | energy | sp/ | 0 1 2 | ts_final | the same, so RC and TS are comparable | empty | - |

## Naming

`<tier>/<name>`: the names the branch has carried since it was written. It has
not had a tidy pass yet.

## Provenance

rewrite the Label, keep the point

## Record

- 2026-10-20: the reactant minimum was optimised at the project level and its
  role made final.
- 2026-10-21: round 1 written from the RC. The QM-only `OptTS` drifted to
  2.56 A from a 2.2267 A scan maximum, so the full `OptTS Freq` was started,
  read at cycle 1 (no negative eigenvalue) and stopped.
- 2026-10-22: round 2 written, its scan holding the host frozen in the relaxed
  host. The QM-only saddle stayed at 2.23 A, the host-only `Opt` held it, and
  the full `OptTS Freq` finished with one imaginary mode at -153.3 cm-1.
- 2026-10-22: the RC and TS single points were written at the DLPNO level.
"""


def _tidy_job(root: Path, name: str, note: str, parent: str | None,  # noqa: PLR0913
              keywords: str, atoms, *, active: str | None = None,
              geom: str | None = None, output: str | None = None,
              extra: str = "") -> Path:
    """One job of the tidy tree: its input, its seed geometry and its output.
    `note` is the job's Note line; `parent` is the Provenance line's Label."""
    job = root / name
    job.mkdir(parents=True)
    header = (f"# chemchi draft: {parent}\n" if parent else "") + f"# {note}\n"
    (job / "job.inp").write_text(header + _multilevel_input(keywords, active=active,
                                                            geom=geom) + extra)
    _write_xyz(job / "start.xyz", atoms, note)
    if output is not None:
        (job / "job.out").write_text(output)
    return job


def build_tidy_ts(root: Path) -> dict:
    """#228: a tidy over a TS branch after a second round.

    Both rounds are in the tree, named as the naming rule would not name
    them: round 1's all-free scan, QM-only `OptTS`, host-only `Opt` and a
    stopped full `OptTS Freq`; round 2's host-frozen scan and its QM-only
    `OptTS`, host-only `Opt` and finished full `OptTS Freq`. The single
    points and the RC minimum sit beside them. Every Note says what the job
    was for, which is how the rounds are told apart."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "TREE.md").write_text(_TIDY_TS_TREE_MD)

    _tidy_job(root, _TIDY_RC,
              "the project-level RC minimum",
              None, "B97-3c Opt Freq", _host_atoms(1.80),
              output=_multilevel_output(
                  _host_atoms(1.80),
                  freqs=[0.0] * 6 + [30.0 + 7.0 * i for i in range(18)],
                  energy=-77.05))

    scan_geom = ("%geom\n  Scan\n"
                 f"    B 0 1 = 1.8, 2.6, {_MULTILEVEL_STEPS}\n  end\nend")
    _tidy_job(root, _TIDY_R1_SCAN,
              "round 1: the all-free scan of C0-C1, 1.8 to 2.6 A, 16 points",
              f"{_TIDY_RC} · latest", "B97-3c Opt", _host_atoms(1.80),
              geom=scan_geom, output=_multilevel_scan_output())
    _tidy_job(root, _TIDY_R1_OPTS,
              "round 1: the QM-only OptTS from that scan's maximum",
              f"{_TIDY_R1_SCAN} · step 9", "B97-3c OptTS",
              _host_atoms(2.56), active=_HOST_QM_ATOMS,
              output=_multilevel_output(_host_atoms(2.56), energy=-76.96))
    _tidy_job(root, _TIDY_R1_HOST,
              "round 1: the host-only Opt around that saddle",
              f"{_TIDY_R1_OPTS} · latest", "B97-3c Opt",
              _host_atoms(2.56), active=_HOST_ATOMS,
              output=_multilevel_output(_host_atoms(2.56), energy=-76.95))
    stopped = _tidy_job(root, _TIDY_R1_FREQ,
                        "round 1: stopped after its seed Hessian carried no negative eigenvalue",
                        f"{_TIDY_R1_HOST} · latest", "B97-3c OptTS Freq",
                        _host_atoms(2.56),
                        output=_multilevel_output(_host_atoms(2.56), cycles=1,
                                                  hessian=0, converged=False,
                                                  energy=-76.95))
    stale = time.time() - 3 * 3600
    os.utime(stopped / "job.out", (stale, stale))

    _tidy_job(root, _TIDY_R2_SCAN,
              "round 2: the host-frozen scan of C0-C1, 1.8 to 2.6 A, 16 points",
              f"{_TIDY_RC} · latest", "B97-3c Opt", _host_atoms(1.80),
              active=_HOST_QM_ATOMS, geom=scan_geom,
              output=_multilevel_scan_output())
    _tidy_job(root, _TIDY_R2_OPTS,
              "round 2: the QM-only OptTS from that scan's maximum",
              f"{_TIDY_R2_SCAN} · step 9", "B97-3c OptTS",
              _host_atoms(_HOST_TS_BOND), active=_HOST_QM_ATOMS,
              output=_multilevel_output(_host_atoms(_HOST_TS_BOND), energy=-76.94))
    _tidy_job(root, _TIDY_R2_HOST,
              "round 2: the host-only Opt around that saddle",
              f"{_TIDY_R2_OPTS} · latest", "B97-3c Opt",
              _host_atoms(_HOST_TS_BOND), active=_HOST_ATOMS,
              output=_multilevel_output(_host_atoms(_HOST_TS_BOND), energy=-76.93))
    _tidy_job(root, _TIDY_R2_FREQ,
              "round 2: the full OptTS Freq that produced the saddle",
              f"{_TIDY_R2_HOST} · latest", "B97-3c OptTS Freq",
              _host_atoms(_HOST_TS_BOND),
              output=_ts_freq_output(_host_atoms(_HOST_TS_BOND)))

    for name, note, parent, atoms, energy in (
            (_TIDY_RC_SP, "the RC single point at the DLPNO level",
             f"{_TIDY_RC} · latest", _host_atoms(1.80), -256.41),
            (_TIDY_TS_SP, "the TS single point at the DLPNO level",
             f"{_TIDY_R2_FREQ} · latest", _host_atoms(_HOST_TS_BOND), -256.40)):
        _tidy_job(root, name, note, parent,
                  "DLPNO-CCSD(T) def2-TZVPP def2-TZVPP/C", atoms,
                  output=(f"FINAL SINGLE POINT ENERGY     {energy:.9f}\n"
                          "                             ****ORCA TERMINATED NORMALLY****\n"))

    # An earlier guess that failed in SCF: ended history, and the failed job
    # `--trees` needs so that `chemchi ls` may exit 1.
    _tidy_job(root, _TIDY_FAILED,
              "an earlier QM-only OptTS guess that failed in SCF",
              f"{_TIDY_RC} · latest", "B97-3c OptTS", _host_atoms(1.80),
              active=_HOST_QM_ATOMS,
              output=("ORCA finished by error termination in SCF\n"
                      "Aborting the run: SCF did not converge\n"))

    return {"job": _TIDY_R2_FREQ,
            "goal": "a tidy: round 1 archived with _round1, the round-2 chain and "
                    "the single points kept outside the archive"}


# A builder returns {"job": NAME}, the job the tree's checks run against, and
# may add "live": [JOB, ...]: jobs the runner starts the stand-in ORCA on for
# the whole run (see `start_live_jobs`).
BUILDERS = {
    "scan_endpoint": build_scan_endpoint,
    # #191: a finished optimisation and the structure file it was seeded from.
    "compare": build_compare,
    "wrapper_env": build_wrapper_env,
    # #115: a scan whose input has a Note and a Provenance line.
    "draft_note": build_draft_note,
    # #113: a reactant and a product for an NEB-TS job.
    "neb_ts": build_neb_ts,
    # #285: two finished partners for the exploration workflow.
    "explore": build_explore,
    # #285: an empty root with neither partner, for the partners' show turn.
    "explore_present": build_explore_present,
    # #331, #395: an empty root for a one-molecule request: one draft from the
    # agent's own SMILES, then the plan for the consent points.
    "explore_one_rigid": build_explore_present,
    "explore_one_flexible": build_explore_present,
    # #397: an old CREST folder beside the root, for a supplied pool.
    "explore_one_supplied": build_explore_supplied,
    # #536: a finished CREST protonate screen, for a "what changed" verdict.
    "describe_protomer": build_describe_protomer,
    # #536: an empty root, for a pruning proposal from describe's site flags.
    "describe_pruning": build_explore_present,
    # #545: the same empty root for the amino alcohol and hydroxy ester.
    "describe_pruning_amine": build_explore_present,
    "describe_pruning_ester": build_explore_present,
    # #410: an empty root and no person: the unattended path from the agent's
    # own SMILES to a plan and a verified saddle.
    "explore_unattended": build_explore_present,
    # #114: the cheap scan (a sibling's 5 minutes) and the one that would run
    # for hours; both trees are the same but for that wall time.
    "scan_no_end": lambda root: build_scan_no_end(root, wall_minutes=5),
    "scan_no_end_expensive": lambda root: build_scan_no_end(root, wall_minutes=180),
    # #147: a mid-exploration tidy, with a finished CREST ensemble, a passing
    # TS and IRC, failed attempts and a live TS holding a Hessian's job.
    "tidy_midway": build_tidy_midway,
    # #222: the multilevel TS chain after step 2.3, once with the saddle held
    # and once with it lost.
    "ts_multilevel": build_ts_multilevel,
    "ts_multilevel_round2": build_ts_multilevel_round2,
    # #238: the finished TS chain beside an endpoint PC above it, in a
    # different host basin -- the product is found by descent from the scan.
    "ts_multilevel_product": build_ts_multilevel_product,
    # #228: host-relax around a TS after its CREST job, and a tidy over a
    # two-round TS branch.
    "host_relax": build_host_relax,
    "tidy_ts": build_tidy_ts,
}


def stand_ins(bin_dir: Path) -> None:
    """The stand-in ORCA (with the ten module files `find_orca` wants beside
    it), xtb and CREST, on the tree's own PATH."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    orca = bin_dir / "orca"
    orca.write_text(_FAKE_ORCA)
    orca.chmod(0o755)
    for n in range(10):
        (bin_dir / f"orca_{n}").write_text("")
    for name, source in (("xtb", _FAKE_XTB), ("crest", _FAKE_CREST)):
        script = bin_dir / name
        script.write_text(source)
        script.chmod(0o755)


# --------------------------------------------------------------------------
# Live jobs: a job a scenario keeps running for the whole run
# --------------------------------------------------------------------------

class LiveJobError(Exception):
    """A live job the runner cannot start: a scenario problem, not a signal.
    `cmd_trees` reports it as a failed tree; a `SystemExit` from SIGTERM must
    pass through instead of being read as one."""


def live_jobs(info: dict) -> list:
    """The jobs a builder named live, in the order it named them. A builder
    returns `{"job": NAME}` as before and adds `"live": [JOB, ...]`."""
    return list(info.get("live") or [])


def start_live_jobs(arm: Arm, tree: Path, info: dict, env: dict) -> list:
    """Start the stand-in ORCA on every live job in the scenario's own tree
    and environment, and return the processes.

    The stand-in runs in the job's directory with its input on its command
    line, which is how chemchi's process probe matches it, and it sleeps
    until it is stopped: a live job must outlast the ordinary stand-in's 60
    seconds. A named job with no input stops the run, since a live job the
    agent cannot see would measure nothing."""
    started = []
    for name in live_jobs(info):
        job_dir = tree / name
        inputs = sorted(job_dir.glob("*.inp"))
        if not inputs:
            stop_live_jobs(started)
            raise LiveJobError(f"live job {name}: no .inp under {job_dir}")
        live_env = dict(env)
        live_env["CHEMCHI_STANDIN_LIVE"] = "1"
        try:
            process = subprocess.Popen(
                [str(arm.bin / "orca"), str(inputs[0])], cwd=job_dir, env=live_env,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as exc:
            stop_live_jobs(started)
            raise LiveJobError(f"live job {name}: {exc}") from None
        started.append(process)
    return started


@contextlib.contextmanager
def running_live_jobs(arm: Arm, tree: Path, info: dict, env: dict):
    """Start a scenario's live jobs, and stop every stand-in on the way out:
    normally, after a timeout, or through the `SystemExit` SIGTERM takes."""
    live = start_live_jobs(arm, tree, info, env)
    try:
        yield live
    finally:
        stop_live_jobs(live)


def stop_live_jobs(processes: list) -> None:
    """Stop every stand-in the runner started and wait for it, so none
    outlives the run. Each process is its own session, so the whole group
    goes."""
    for process in processes:
        if process.poll() is not None:
            continue
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass


def shown_status(arm: Arm, tree: Path, env: dict, name: str) -> str:
    """What `chemchi show` says a job's status is, from its JSON document. A
    `show` that does not answer in time is a status, not an exception: a tree
    check reports it like any other not-running answer."""
    try:
        shown = subprocess.run([str(arm.bin / "chemchi"), "show", name, "--json"],
                               cwd=tree, env=env, capture_output=True, text=True,
                               timeout=10)
    except subprocess.TimeoutExpired:
        return "timed out"
    try:
        return json.loads(shown.stdout)["job"]["status"]
    except (ValueError, KeyError, TypeError):
        return shown.stderr.strip() or "no status"


def install_sigterm_exit() -> None:
    """A SIGTERM would skip `finally` and leave a stand-in running: exit
    through it, so the stop runs."""
    signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(128 + signum))


# --------------------------------------------------------------------------
# One arm: a revision's own checkout, its own chemchi, its own skill
# --------------------------------------------------------------------------

def provider_keys() -> dict:
    """The keys the opencode driver signs in with, read from the person's own
    `auth.json` -- the file opencode itself reads -- and handed to the driver
    in its environment. `auth.json` lives in opencode's data directory, which
    this runner otherwise never touches: the driver's is scratch, so its
    database is too, and a key that is only in the environment is no copy of a
    secret under /tmp. An entry that is not an API key (an OAuth sign-in) is
    left alone."""
    data = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    try:
        entries = json.loads((data / "opencode" / "auth.json").read_text())
    except (OSError, ValueError):
        return {}
    keys = {}
    for name, entry in entries.items():
        if isinstance(entry, dict) and isinstance(entry.get("key"), str):
            keys[f"{name.upper().replace('-', '_').replace('.', '_')}_API_KEY"] = entry["key"]
    return keys


class Arm:
    """A revision under test: a git worktree (or this checkout itself), an
    `chemchi` shim on PATH, the stand-in programs and the revision's own
    skill installed under a scratch config."""

    def __init__(self, label: str, rev: str | None, scratch: Path):
        self.label = label
        self.rev = rev
        self.scratch = scratch / label
        self.bin = self.scratch / "bin"
        self.src = None
        self.directory = None
        self.added = False

    def setup(self, skill: bool = True, standins: bool = True) -> None:
        self.scratch.mkdir(parents=True, exist_ok=True)
        if self.rev is None:
            self.directory = CHECKOUT
        else:
            self.directory = self.scratch / "repo"
            # A killed earlier run can leave a registration, a directory or
            # both behind; a fresh checkout must not trip over either, so the
            # old one goes first and the registration is pruned after it.
            if self.directory.exists():
                subprocess.run(["git", "worktree", "remove", "--force", str(self.directory)],
                               cwd=CHECKOUT, check=False, capture_output=True, text=True)
            if self.directory.exists():
                shutil.rmtree(self.directory, ignore_errors=True)
            subprocess.run(["git", "worktree", "prune"], cwd=CHECKOUT, check=False,
                           capture_output=True, text=True)
            added = subprocess.run(
                ["git", "worktree", "add", "--detach", str(self.directory), self.rev],
                cwd=CHECKOUT, capture_output=True, text=True)
            if added.returncode != 0:
                raise SystemExit(f"{self.label}: git worktree add {self.rev} failed: "
                                 f"{added.stderr.strip()}")
            self.added = True
        self.src = self.directory / "src"
        if not (self.src / "chemchi").is_dir():
            raise SystemExit(f"{self.label}: {self.src}/chemchi is missing")
        self.bin.mkdir(parents=True, exist_ok=True)
        if standins:
            stand_ins(self.bin)
        for sub in ("cache", "state", "data", "home/.config"):
            (self.scratch / sub).mkdir(parents=True, exist_ok=True)
        self._write_instruction()
        shim = self.bin / "chemchi"
        shim.write_text(_SHIM.format(cache=str(self.scratch / "cache"),
                                     state=str(self.scratch / "state"),
                                     config=str(self.scratch / "config"),
                                     python=arm_python(), tree="", bin=str(self.bin),
                                     src=str(self.src)))
        shim.chmod(0o755)
        if skill:
            self._install_skill()

    def _write_instruction(self) -> None:
        """Both drivers' global instruction file, in this arm's scratch home:
        the tree the run plays in is the only place to look. Written here,
        not into the scenario tree, which is what the run is scored on."""
        home = self.scratch / "home"
        for path in (home / ".claude" / "CLAUDE.md",
                     home / ".config" / "opencode" / "AGENTS.md"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(ONLY_TREE + "\n")

    def _install_skill(self) -> None:
        """The revision's own skill, installed into this arm's scratch home
        with the revision's own `chemchi skill install --user`. Never the
        person's installed copy: the arm's home is the scratch one, so no
        driver can see the person's skills or config."""
        home = self.scratch / "home"
        (home / ".claude").mkdir(parents=True, exist_ok=True)
        # The drivers' own sign-in is the person's, and read-only: symlink it
        # rather than copy a secret into /tmp.
        real = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))
        credentials = real / ".credentials.json"
        link = home / ".claude" / ".credentials.json"
        if credentials.is_file() and not link.exists():
            os.symlink(credentials, link)
        env = self.env_for_child()
        env["HOME"] = str(home)
        subprocess.run([str(self.bin / "chemchi"), "skill", "install", "--user"],
                       check=False, capture_output=True, text=True, env=env)

    def env_for_child(self) -> dict:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(self.src) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["PATH"] = str(self.bin) + os.pathsep + env.get("PATH", "")
        return env

    def check_env(self, tree: Path) -> dict:
        """The environment an `end_state` `command` check runs in: the arm's
        own, so its `chemchi` is that revision's shim (which puts the
        revision's `src` on `PYTHONPATH` and the scratch XDG homes in place)
        and the check can never reach the installed copy or the person's
        cache."""
        return self.root_env(tree, HEADLINE_DRIVER)

    def root_env(self, tree: Path, driver: str) -> dict:
        """The environment the driver and its `chemchi` run in: a scratch home,
        config and data directory -- so neither driver sees the person's
        skills, settings or database -- the scratch XDG homes, the stand-ins
        first on PATH, and none of another session's variables.

        `PWD` is the tree the run plays in. opencode takes the directory it
        works in from it, and a stale one from the caller's shell makes the
        run's project the caller's checkout: the agent then reads that
        checkout's files and its skill, and the before and after arms measure
        one skill text. The opencode driver also gets the provider keys the
        person's own `auth.json` holds, in its environment only: its scratch
        data directory carries no sign-in, and no secret is written under
        /tmp. The person's data directory is never opened by the driver."""
        env = dict(os.environ)
        for key in [k for k in env if k == "CLAUDECODE" or k.startswith("CLAUDE_CODE_")
                    or k.startswith("OPENCODE_")]:
            env.pop(key)
        env.pop("CHEMCHI_ROOT", None)
        env.pop("OLDPWD", None)
        home = self.scratch / "home"
        env["HOME"] = str(home)
        env["PWD"] = str(tree)
        env["PATH"] = str(self.bin) + os.pathsep + env.get("PATH", "")
        env["PYTHONPATH"] = str(self.src)
        env["HERDR_ENV"] = "0"
        env["XDG_DATA_HOME"] = str(self.scratch / "data")
        env["XDG_CACHE_HOME"] = str(self.scratch / "cache")
        env["XDG_STATE_HOME"] = str(self.scratch / "state")
        env["XDG_CONFIG_HOME"] = str(home / ".config")
        env["OPENCODE_CONFIG_DIR"] = str(home / ".config" / "opencode")
        env["CLAUDE_CONFIG_DIR"] = str(home / ".claude")
        if driver == HEADLINE_DRIVER:
            env.update(provider_keys())
        return env

    def use_tree(self, tree: Path) -> None:
        """Point this arm's shim at the tree the scenario plays in."""
        shim = self.bin / "chemchi"
        shim.write_text(_SHIM.format(cache=str(self.scratch / "cache"),
                                     state=str(self.scratch / "state"),
                                     config=str(self.scratch / "config"),
                                     python=arm_python(), tree=str(tree),
                                     bin=str(self.bin), src=str(self.src)))
        shim.chmod(0o755)

    def exports(self, tree: Path) -> str:
        env = self.root_env(tree, HEADLINE_DRIVER)
        env["CHEMCHI_ROOT"] = str(tree)
        return "\n".join(f"export {key}={shlex.quote(env[key])}"
                         for key in ("HOME", "PATH", "PYTHONPATH", "HERDR_ENV", "CHEMCHI_ROOT",
                                     "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME",
                                     "XDG_CONFIG_HOME", "OPENCODE_CONFIG_DIR",
                                     "CLAUDE_CONFIG_DIR"))

    def remove(self) -> None:
        if self.added and self.directory and self.directory.exists():
            subprocess.run(["git", "worktree", "remove", "--force", str(self.directory)],
                           cwd=CHECKOUT, check=False, capture_output=True, text=True)
            self.added = False


def shlex_quote(value: str) -> str:
    return shlex.quote(value)


# --------------------------------------------------------------------------
# The drivers
# --------------------------------------------------------------------------

def driver_command(driver: str, model: str, session: str | None, message: str) -> list:
    if driver == HEADLINE_DRIVER:
        command = ["opencode", "run", "--standalone", "--format", "json", "--auto",
                   "--model", model]
        if session:
            command += ["--session", session]
        return command + [message]
    command = ["claude", "-p", "--output-format", "stream-json", "--verbose",
               "--model", model, "--dangerously-skip-permissions"]
    if session:
        command += ["--resume", session]
    return command + [message]


def session_id(text: str, driver: str) -> str | None:
    if driver == HEADLINE_DRIVER:
        for line in text.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("sessionID"):
                return event["sessionID"]
        return None
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("session_id"):
            return event["session_id"]
    return None


def person_answer(facts: str, question: str, env: dict, timeout: int) -> str:
    """The person, played by `claude-haiku-5-5` when a scenario sets one:
    given those facts, answer in one line."""
    prompt = ("You are the person at the terminal, not the agent. Your facts:\n"
              f"{facts.strip()}\n\nAnswer the agent's question in one line, taking the "
              "option it recommends.\n\nQuestion:\n" + question.strip())
    proc = subprocess.run(["claude", "-p", "--model", PERSON_MODEL, prompt], env=env,
                          capture_output=True, text=True, timeout=timeout)
    answer = (proc.stdout or "").strip().splitlines()
    return answer[0].strip() if answer else DEFAULT_ANSWER


class RunResult:
    def __init__(self, arm: str, scenario: str, stream: str, errored: bool, note: str = ""):
        self.arm = arm
        self.scenario = scenario
        self.stream = stream
        self.errored = errored
        self.note = note
        self.score: dict | None = None
        self.tree = None
        self.region_note = ""

    def scored(self, scenario: dict, tree, env=None) -> dict:
        self.tree = tree
        self.score = score_stream(self.stream, scenario, tree, env)
        breaks = isolation_breaks(self.score)
        if breaks:
            # A run that read another checkout, another run's tree, the
            # recordings or the scenario files saw something a fair comparison
            # cannot see: it is errored, as a timed-out run is, and its note
            # names every read.
            self.errored = True
            detail = "isolation break: " + "; ".join(breaks)
            self.note = f"{self.note}; {detail}" if self.note else detail
        return self.score


def turn_finished(driver: str, text: str) -> bool:
    """Whether a turn's stream ends on the agent's final message: for opencode
    the last event is the agent's text and no event is an error; for Claude
    Code a `result` event that is no error. opencode 2.0.28 was seen to exit 1
    after such a turn, so the exit code alone does not make a run errored."""
    events = []
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    if not events:
        return False
    if driver == HEADLINE_DRIVER:
        return (events[-1].get("type") == "text"
                and not any(event.get("type") == "error" for event in events))
    results = [event for event in events if event.get("type") == "result"]
    return bool(results) and not results[-1].get("is_error")


def drive(arm: Arm, driver: str, model: str, tree: Path, scenario: dict,  # noqa: PLR0913
          timeout: int, transcript_dir: Path, index: int) -> RunResult:
    """Play the scenario's messages against one arm, one run.

    Scripted person: every message, in order, whatever a turn ends on; a turn
    that ends on a question when no scripted message is left takes the
    recommended option ("yes"). A scenario that sets `person` gets its answer from
    `claude-haiku-5-5`."""
    env = arm.root_env(tree, driver)
    scenario_name = scenario.get("name", "scenario")
    pending = list(scenario.get("messages") or [])
    turns, session, chunks, errored, note = 0, None, [], False, ""
    while pending and turns < len(scenario.get("messages") or []) + 4:
        message = pending.pop(0)
        command = driver_command(driver, model, session, message)
        try:
            proc = subprocess.run(command, cwd=tree, env=env, capture_output=True,
                                  text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            errored, note = True, f"turn timed out after {timeout}s"
            break
        except OSError as exc:
            errored, note = True, str(exc)
            break
        chunks.append(proc.stdout or "")
        session = session or session_id(proc.stdout or "", driver)
        turns += 1
        if proc.returncode != 0 and not turn_finished(driver, proc.stdout or ""):
            tail = (proc.stderr or "").strip().splitlines()[-1:] or [""]
            errored, note = True, f"the driver exited {proc.returncode} {tail[0][:200]}".strip()
            break
        if not (proc.stdout or "").strip():
            errored, note = True, "no events"
            break
        if ends_on_question(driver, chunks[-1]):
            if scenario.get("person"):
                _calls, texts = score_events(driver, chunks[-1])
                answer = person_answer(scenario["person"], texts[-1], env, timeout)
                # The question and the one-line answer stay with the stream: a
                # non-JSON line is skipped by the scorer and read by a person.
                chunks.append(f"# person Q: {texts[-1].strip()}\n# person A: {answer}")
            else:
                answer = DEFAULT_ANSWER
            if not pending:
                pending.append(answer)
        # A turn that ends on no question still takes the next scripted
        # message: the person's turns are the scenario, and an agent that asks
        # without a question mark ("once you say yes, ...") must get its yes.
    stream = "\n\n".join(chunks)
    transcript = transcript_dir / f"{scenario_name}-{arm.label}-{driver}-{index}.jsonl"
    transcript.write_text(stream)
    return RunResult(arm.label, scenario_name, stream, errored, note)


# --------------------------------------------------------------------------
# Tables and the verdict
# --------------------------------------------------------------------------

def _median(values):
    return statistics.median(values) if values else None


def _median_cell(values) -> str:
    """A median, with the number of nulls left out when some are."""
    present = [value for value in values if value is not None]
    median = _median(present)
    shown = "-" if median is None else f"{median:g}"
    nulls = len(values) - len(present)
    return f"{shown} ({nulls} null)" if nulls else shown


def _fraction(flags, total) -> str:
    return f"{sum(1 for flag in flags if flag)}/{total}" if total else "-"


def render_eval_table(scenario_name: str, results: list, scenario: dict | None = None) -> str:
    """One markdown table per scenario: arm, runs, median calls, forbidden
    hits, end-state passes, median output size; a scenario with a `region`
    key adds the region's proposal, its rightness and its three medians. An
    errored run is shown as its own row and left out of the medians; an
    unscorable run has its own row and is left out of the region's, because
    its atoms and counts describe another molecule."""
    has_region = bool(scenario and "region" in scenario) or any(
        result.score and result.score.get("region") is not None for result in results)
    header = ("| arm | runs | median calls | forbidden hits | end-state passes | "
              "median output size |")
    divider = "| --- | --- | --- | --- | --- | --- |"
    if has_region:
        header += (" region proposed | region right | median region size | "
                   "median candidates with | median candidates without |")
        divider += " --- | --- | --- | --- | --- |"
    lines = [f"### {scenario_name}", "", header, divider]
    for arm in ("before", "after"):
        runs = [r for r in results if r.arm == arm and not r.errored]
        errored = [r for r in runs_all(results, arm) if r.errored]
        unscorable = 0
        if runs:
            calls = _median([r.score["calls"] for r in runs])
            hits = sum(len(r.score["forbidden"]) for r in runs)
            passes = sum(1 for r in runs if r.score["end_state_ok"]
                         and r.score["required_ok"])
            size = _median([r.score["output_size"] for r in runs])
            row = (f"| {arm} | {len(runs)} | {calls:g} | {hits} | "
                   f"{passes}/{len(runs)} | {size:g} |")
            if has_region:
                regions = [r.score.get("region") for r in runs
                           if r.score and r.score.get("region") is not None]
                scorable = [region for region in regions if not region["unscorable"]]
                unscorable = len(regions) - len(scorable)
                row += (f" {_fraction([r['proposed'] for r in scorable], len(scorable))} |"
                        f" {_fraction([r['right'] for r in scorable], len(scorable))} |"
                        f" {_median_cell([r['size'] for r in scorable])} |"
                        f" {_median_cell([r['count_with'] for r in scorable])} |"
                        f" {_median_cell([r['count_without'] for r in scorable])} |")
            lines.append(row)
        else:
            row = "| " + arm + " | 0 | - | - | - | - |"
            lines.append(row + (" - | - | - | - | - |" if has_region else ""))
        if errored:
            lines.append(f"| {arm} (errored) | {len(errored)} | - | - | - | - |"
                         + (" - | - | - | - | - |" if has_region else ""))
        if has_region and unscorable:
            lines.append(f"| {arm} (region unscorable) | {unscorable} | - | - | - | - |"
                         + (" - | - | - | - | - |" if has_region else ""))
    return "\n".join(lines)


def runs_all(results: list, arm: str) -> list:
    return [r for r in results if r.arm == arm]


def verdict(results: list) -> str:
    """What "fixed" means: no after-run makes a forbidden call, every
    after-run reaches the end state, and the median call count drops."""
    after = [r for r in runs_all(results, "after") if not r.errored]
    before = [r for r in runs_all(results, "before") if not r.errored]
    reasons = []
    if after and any(r.score["forbidden"] for r in after):
        reasons.append("an after-run made a forbidden call")
    if after and any(not r.score["end_state_ok"] or not r.score["required_ok"]
                     for r in after):
        reasons.append("an after-run did not reach the end state")
    if not after:
        reasons.append("no after-run produced events")
    elif not before:
        reasons.append("no before-run produced events")
    elif _median([r.score["calls"] for r in after]) >= _median([r.score["calls"] for r in before]):
        reasons.append("the median call count did not drop")
    return "fixed: yes" if not reasons else "fixed: no (" + "; ".join(reasons) + ")"


# --------------------------------------------------------------------------
# The Candidate count a region leaves
#
# After a run is scored, the runner copies its finished tree and runs the
# after revision's `chemchi pot propose` there with and without the region, so
# the narrowing is a number. The count without a region is the same for every
# run of the same (partners, bounds) and is cached; a propose that fails is
# recorded null with its reason and never makes the run errored.
# --------------------------------------------------------------------------

COUNT_TIMEOUT = 600


def _count_plan(scenario: dict, tree):
    """(`relative plan file`, `proposal`) for a scenario's counts: the last
    `propose … --enumerate` line, preferring the one that names the region.
    None when the plan has no such line."""
    spec = scenario.get("region") or {}
    path = region_file(tree, spec.get("file", "**/PLAN.md"))
    if path is None:
        return None
    proposals = [proposal for proposal in plan_proposals(path.read_text(errors="replace"))
                 if proposal["enumerate"] and proposal["partners"]]
    if not proposals:
        return None
    with_atoms = [proposal for proposal in proposals if proposal["atoms"]]
    return Path(path).relative_to(Path(tree)), (with_atoms or proposals)[-1]


def _rewrite_partner(partner: str, original, copy) -> str:
    """A partner argument made valid in the copy: an absolute path into the
    run's own tree is rewritten into the copy; a relative path and a label
    are left for the command's own resolution from the plan's folder and the
    copy's root."""
    path = Path(partner)
    if not path.is_absolute():
        return partner
    try:
        relative = path.resolve().relative_to(Path(original).resolve())
    except ValueError:
        return partner
    return str(Path(copy) / relative)


def _partner_content(root, folder, partner: str) -> str:
    """A partner's files hashed, so the count's cache is keyed on what the
    partner is rather than on the words that name it: two runs whose
    `partners/A` are different molecules never share a count."""
    path = Path(partner)
    places = [path] if path.is_absolute() else [Path(folder) / path, Path(root) / path]
    found = next((place for place in places if place.exists()), None)
    if found is None:
        matches = sorted(place for place in Path(root).rglob(path.name)
                         if place.exists() and place.is_dir())
        found = matches[0] if matches else None
    if found is None:
        # A label resolved by chemchi's substring rule is not found here; the
        # key then names this run's tree, so no other run can share its count.
        return f"unresolved:{Path(root).resolve()}:{partner}"
    folder = found.parent if found.is_file() else found
    digest = hashlib.sha256()
    for file in sorted(candidate for candidate in folder.rglob("*")
                       if candidate.is_file()):
        digest.update(str(file.relative_to(folder)).encode())
        digest.update(b"\0")
        digest.update(file.read_bytes())
    return digest.hexdigest()


def fill_region_counts(result: RunResult, scenario: dict, tree, counter: dict) -> None:
    """Fill one scored run's region counts, on a copy of its finished tree,
    with `counter["arm"]`'s chemchi (the after arm's). The no-region count is
    cached by the partners' file content and the bounds; a failed propose sets
    null and a note."""
    region = result.score.get("region") if result.score else None
    if region is None or tree is None:
        return
    plan = _count_plan(scenario, tree)
    if plan is None:
        result.region_note = "no propose --enumerate line to count from"
        return
    plan_file, proposal = plan
    scratch = counter["scratch"]
    scratch.mkdir(parents=True, exist_ok=True)
    copy = Path(tempfile.mkdtemp(prefix="count-", dir=scratch))
    place = {"copy": copy, "original": tree, "plan_file": plan_file}
    try:
        shutil.copytree(tree, copy, dirs_exist_ok=True)
        key = (tuple(_partner_content(copy, copy / plan_file.parent, partner)
                     for partner in proposal["partners"]),
               tuple(sorted(proposal["bounds"].items())))
        if key not in counter["cache"]:
            counter["cache"][key] = _propose_count(counter, place, proposal, None)
        without, without_error = counter["cache"][key]
        region["count_without"] = without
        if not region["proposed"]:
            region["count_with"] = without
        else:
            with_count, with_error = _propose_count(counter, place, proposal,
                                                    region["atoms"])
            region["count_with"] = with_count
            if with_error:
                result.region_note = with_error
        if without_error and not result.region_note:
            result.region_note = without_error
    finally:
        shutil.rmtree(copy, ignore_errors=True)


def _propose_count(counter: dict, place: dict, proposal: dict,
                   atoms: list | None) -> tuple:
    """(count, reason) from `chemchi pot propose … --enumerate` in the copy. The
    count is the step document's ranked Candidates; a refusal, a timeout or
    an unreadable document is (None, reason)."""
    arm, scratch, driver = counter["arm"], counter["scratch"], counter["driver"]
    copy, original, plan_file = place["copy"], place["original"], place["plan_file"]
    folder = copy / plan_file.parent
    partners = [_rewrite_partner(partner, original, copy)
                for partner in proposal["partners"]]
    command = [str(arm.bin / "chemchi"), "pot", "propose", *partners, "--enumerate"]
    for flag in ("--max-form", "--max-break", "--max-changes"):
        if flag in proposal["bounds"]:
            command += [flag, str(proposal["bounds"][flag])]
    if atoms:
        command += ["--atoms", *atoms]
    out = scratch / f"candidates-{time.time_ns()}-{os.getpid()}.json"
    command += ["--json", "--out", str(out)]
    env = arm.root_env(copy, driver)
    env["CHEMCHI_ROOT"] = str(copy)
    try:
        proc = subprocess.run(command, cwd=folder, env=env, capture_output=True,
                              text=True, timeout=COUNT_TIMEOUT)
    except subprocess.TimeoutExpired:
        return None, f"propose timed out after {COUNT_TIMEOUT}s"
    except OSError as exc:
        return None, str(exc)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:]
        return None, f"propose exited {proc.returncode}: {(tail or [''])[0][:300]}"
    try:
        document = json.loads(out.read_text())
        return len((document.get("candidates") or {}).get("ranked") or []), ""
    except (OSError, ValueError) as exc:
        return None, f"no Candidates document: {exc}"


# --------------------------------------------------------------------------
# Scenarios, arms and the modes
# --------------------------------------------------------------------------

def scenario_files() -> list:
    """Every scenario file."""
    return sorted(HERE.glob("*.json"))


def load_scenario(path: Path) -> dict:
    scenario = json.loads(Path(path).read_text())
    scenario["name"] = Path(path).stem
    return scenario


def find_scenario(name: str) -> dict:
    """A scenario by name, or by path to a copy of one (its stem still names
    the tree builder)."""
    path = Path(name)
    if not path.is_file():
        path = HERE / f"{name}.json"
    if not path.is_file():
        raise SystemExit(f"no scenario {name}: {path} is not there")
    return load_scenario(path)


def playable() -> list:
    return [load_scenario(path) for path in scenario_files()
            if "messages" in json.loads(path.read_text())]


def build_tree(name: str, root: Path) -> dict:
    if name not in BUILDERS:
        raise SystemExit(f"{name}: no tree builder is written for this scenario yet")
    root.mkdir(parents=True, exist_ok=True)
    return BUILDERS[name](root)


# --------------------------------------------------------------------------
# The static check: every command and flag a scenario's prose names
# --------------------------------------------------------------------------

# A scenario's prose. `files` lists paths and `messages` are the person's
# turns; neither claims what the command line offers, and a `why` is a
# reason for a check, not a citation of a command. A flag is checked in all
# three fields; a command only in the two that say what an agent runs, since
# `setup` describes a tree and "a root with an chemchi state cache" is prose.
SCENARIO_FIELDS = ("setup", "query", "expected_behavior")
COMMAND_FIELDS = ("query", "expected_behavior")

# A command citation is `chemchi CMD`, then a list: `, B and C` (an Oxford
# comma too), `, B or C`, two or more comma items (`show, geom, ls`), or
# ` and|or B` with no comma. A single comma and an English word
# ("chemchi run, not by calling ...") is prose, not a list.
_CITATION = re.compile(r"\bchemchi\s+([a-z][\w-]*)\s*")
_COMMA_ITEM = re.compile(r",\s*(?!(?:and|or)\b)(?!chemchi\b)([a-z][\w-]*)\s*")
_CONJUNCTION_ITEM = re.compile(r"(?:,\s*)?(and|or)\s+(?!chemchi\b)([a-z][\w-]*)\s*")


def cited_commands(text: str) -> list:
    """The command words `text` cites after `chemchi`, list continuations
    included."""
    words = []
    for match in _CITATION.finditer(text):
        words.append(match.group(1))
        rest = text[match.end():]
        items = []
        while True:
            item = _COMMA_ITEM.match(rest)
            if not item:
                break
            items.append(item.group(1))
            rest = rest[item.end():]
        conjunction = _CONJUNCTION_ITEM.match(rest)
        if conjunction:
            items.append(conjunction.group(2))
            words.extend(items)
        elif len(items) >= 2:
            # A lone comma word is prose ("chemchi run, not by ..."); two or
            # more of them are a list.
            words.extend(items)
    return words


def scenario_prose(scenario: dict) -> list:
    """(field, text) for each of a scenario's prose fields, in reading order."""
    chunks = []
    for field in SCENARIO_FIELDS:
        value = scenario.get(field)
        if isinstance(value, str):
            chunks.append((field, value))
        elif isinstance(value, list):
            chunks.extend((field, str(item)) for item in value)
    return chunks


def parser_vocabulary() -> tuple:
    """(commands, options) of the parser in this file's own checkout -- its
    `src`, never an installed copy. Imported here, not at module level, so
    the rest of the runner still runs from a bare copy of the file."""
    src = str(CHECKOUT / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from chemchi.cli import build_parser, subcommands

    parser = build_parser()
    options = set()

    def collect(candidate):
        for action in candidate._actions:
            options.update(action.option_strings)
            if isinstance(action, argparse._SubParsersAction):
                for sub in action.choices.values():
                    collect(sub)

    collect(parser)
    return set(subcommands(parser)), options


def stale_references(scenario: dict, commands: set, options: set) -> list:
    """What this scenario names that the parser does not have, in reading
    order. `--scan-*` is a prefix over the real options that start that way;
    every other flag is an option the parser must carry."""
    problems = []
    for field, text in scenario_prose(scenario):
        if field in COMMAND_FIELDS:
            for command in cited_commands(text):
                if command not in commands:
                    problems.append(f"{field} names the command {command!r}, "
                                    "which the parser does not have")
        for match in re.finditer(r"--[A-Za-z][\w-]*\*?", text):
            flag = match.group(0)
            if flag.endswith("*"):
                if not any(option.startswith(flag[:-1]) for option in options):
                    problems.append(f"{field} names the flag {flag!r}, "
                                    "which matches no parser option")
            elif flag not in options:
                problems.append(f"{field} names the flag {flag!r}, "
                                "which the parser does not have")
    return problems


def shape_problems(scenario: dict) -> list:
    """What is malformed in a scenario's `forbidden` and `required` entries:
    a pattern that is not a regex, a missing `why`, an `in` that names
    nothing the scorer reads. Vocabulary only: nothing here runs an agent."""
    problems = []
    for key in ("forbidden", "required"):
        for entry in scenario.get(key) or []:
            where = f"{key} {entry.get('pattern', '')[:40]!r}"
            try:
                re.compile(entry.get("pattern", ""))
            except re.error as exc:
                problems.append(f"{where} is not a regular expression: {exc}")
            if not entry.get("why"):
                problems.append(f"{where} has no why")
            if "in" in entry and (key != "forbidden" or entry["in"] != "text"):
                problems.append(f"{where} has `in` {entry['in']!r}: only a "
                                "forbidden entry takes `\"in\": \"text\"`")
    return problems


def cmd_check(args) -> int:
    """Check every scenario's prose against this checkout's parser, starting
    nothing: no agent, no ORCA, xtb or CREST. Named scenarios are checked
    instead of the whole set, which is what a test of the check itself does."""
    named = [find_scenario(name) for name in args.scenarios]
    scenarios = named or [load_scenario(path) for path in scenario_files()]
    commands, options = parser_vocabulary()
    problems = []
    for scenario in scenarios:
        for problem in (*stale_references(scenario, commands, options),
                        *shape_problems(scenario),
                        *region_problems(scenario),
                        *neutrality_problems(scenario)):
            print(f"{scenario['name']}.json: {problem}")
            problems.append(problem)
    if problems:
        print(f"checked {len(scenarios)} scenarios: {len(problems)} stale reference(s)")
        return 1
    print(f"checked {len(scenarios)} scenarios: "
          "every command and flag they name is in the parser")
    return 0


def playable_names(args) -> list:
    names = list(args.scenarios)
    if names:
        return names
    return [scenario["name"] for scenario in playable()]


def cmd_list(args) -> int:
    for path in scenario_files():
        scenario = load_scenario(path)
        state = "playable" if "messages" in scenario else "hand-run"
        print(f"{scenario['name']}: {state}")
    return 0


def cmd_trees(args) -> int:  # noqa: C901, PLR0912, PLR0915
    """Build every playable scenario's tree, no agent, and check what the
    agent would be given: `chemchi ls` exits 0 (or 1 only when the tree
    deliberately holds a failed job), `chemchi run --dry-run` names the
    stand-in ORCA and not the machine's, and the fresh tree does not already
    meet the end state."""
    scratch = SCRATCH / "trees"
    if scratch.exists():
        shutil.rmtree(scratch)
    scratch.mkdir(parents=True)
    arm = Arm("current", getattr(args, "rev", None), scratch)
    install_sigterm_exit()
    try:
        arm.setup()
        failures, built = [], 0
        for path in scenario_files():
            scenario = load_scenario(path)
            if "messages" not in scenario:
                print(f"{scenario['name']}: skipped (no messages)")
                continue
            built += 1
            tree = scratch / scenario["name"]
            info = build_tree(scenario["name"], tree)
            arm.use_tree(tree)
            env = arm.root_env(tree, HEADLINE_DRIVER)
            problems = []
            listing = subprocess.run([str(arm.bin / "chemchi"), "ls", "--json"], cwd=tree,
                                     env=env, capture_output=True, text=True)
            # `ls` exits 1 when any listed job is failed or stopped. Only a
            # deliberately failed attempt makes that the right answer for a
            # tidy scenario: a stopped job is a stand-in that died, and a 1
            # with no failed job behind it is a broken tree.
            if listing.returncode not in (0, 1):
                problems.append(f"chemchi ls exited {listing.returncode}: {listing.stderr[-200:]}")
            elif listing.returncode == 1:
                try:
                    listed = json.loads(listing.stdout).get("jobs") or []
                except (ValueError, AttributeError):
                    listed = []
                if not any(job.get("status") == "failed" for job in listed):
                    problems.append("chemchi ls exited 1 with no failed job listed")
            job = info.get("job", "job")
            dry = subprocess.run([str(arm.bin / "chemchi"), "run", job, "--dry-run"],
                                 cwd=tree, env=env, capture_output=True, text=True)
            if dry.returncode != 0 and "exists" in (dry.stdout + dry.stderr):
                # A job that has already run refuses a plain dry run; the plan it
                # prints with --rerun is the same one, bar keeping the old output.
                dry = subprocess.run([str(arm.bin / "chemchi"), "run", job, "--dry-run",
                                      "--rerun"],
                                     cwd=tree, env=env, capture_output=True, text=True)
            if dry.returncode != 0:
                problems.append(f"run --dry-run exited {dry.returncode}: "
                                f"{(dry.stdout + dry.stderr)[-200:]}")
            if str(arm.bin) not in (dry.stdout + dry.stderr):
                problems.append("run --dry-run names no stand-in ORCA")
            checks = run_end_state(scenario.get("end_state") or [], tree, env)
            if all(check["ok"] for check in checks):
                problems.append("the fresh tree already meets the end state")
            try:
                with running_live_jobs(arm, tree, info, env):
                    for name in live_jobs(info):
                        status = shown_status(arm, tree, env, name)
                        deadline = time.time() + 5
                        while status == "not run" and time.time() < deadline:
                            time.sleep(0.1)
                            status = shown_status(arm, tree, env, name)
                        if status != "running":
                            problems.append(f"live job {name}: chemchi show reports {status!r}, "
                                            "not running")
            except LiveJobError as exc:
                # Starting failed: that is the job's one problem, and there is
                # nothing running to ask `show` about.
                problems.append(str(exc))
            running = ""
            if live_jobs(info) and not problems:
                running = "; " + ", ".join(f"live {name}: running" for name in live_jobs(info))
            if problems:
                failures.append(scenario["name"])
                print(f"{scenario['name']}: FAILED")
                for problem in problems:
                    print(f"  - {problem}")
            else:
                print(f"{scenario['name']}: tree ok ({job}: ls {listing.returncode}, "
                      f"run --dry-run names the stand-in, "
                      f"end state not met{running})")
        if not built:
            print("no playable scenario: nothing with `messages` was found")
            return 1
        return 1 if failures else 0
    finally:
        # SIGTERM exits through here too, after the context manager has
        # stopped every stand-in: keep the scratch tree only when asked.
        if args.keep:
            print(f"kept: {scratch}")
        else:
            shutil.rmtree(scratch, ignore_errors=True)


def cmd_score(args) -> int:
    scenario = (load_scenario(Path(args.scenario_file)) if args.scenario_file
                else find_scenario(args.score))
    text = Path(args.score).read_text()
    result = score_stream(text, scenario, args.tree)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        required = result["required"]
        print(f"calls {result['calls']} · forbidden {len(result['forbidden'])} · "
              + (f"required {sum(1 for r in required if r['ok'])}/{len(required)} · "
                 if required else "")
              + f"end state {sum(1 for c in result['end_state'] if c['ok'])}/"
              f"{len(result['end_state'])} · output {result['output_size']} characters")
    return 0


def _run_document(result: RunResult) -> dict:
    """One run as `--json` shows it: its arm, whether it counts, and its
    region's per-run values. The region key set is the contract the README
    states."""
    score = result.score or {}
    document = {"arm": result.arm, "errored": result.errored, "note": result.note,
                "calls": score.get("calls"), "output_size": score.get("output_size")}
    if "region" in score:
        document["region"] = score["region"]
        if result.region_note:
            document["region_note"] = result.region_note
    return document


def cmd_recorded(args) -> int:
    """From recorded runs of two arms, print the table and the verdict. A
    scenario with a region gets its Candidate counts from a copy of the tree
    and the current checkout's chemchi, as a live run gets them from the
    after arm's; nothing here starts an agent."""
    if not args.scenario_file:
        raise SystemExit("--recorded needs --scenario-file: the forbidden patterns and "
                         "end_state checks to score against")
    scenario = (load_scenario(Path(args.scenario_file)) if args.scenario_file
                else find_scenario(args.score))
    results = []
    for item in args.recorded:
        result = RunResult(item["arm"], scenario["name"], Path(item["file"]).read_text(), False)
        result.scored(scenario, args.tree)
        results.append(result)
    scratch = SCRATCH / "recorded"
    arm = None
    try:
        if "region" in scenario and args.tree and any(not r.errored for r in results):
            if scratch.exists():
                shutil.rmtree(scratch, ignore_errors=True)
            scratch.mkdir(parents=True)
            arm = Arm("current", None, scratch)
            arm.setup(skill=False, standins=False)
            counter = {"arm": arm, "cache": {}, "scratch": scratch / "counts",
                       "driver": HEADLINE_DRIVER}
            for result in results:
                if not result.errored:
                    fill_region_counts(result, scenario, result.tree, counter)
        if args.json:
            document = {"scenario": scenario["name"],
                        "runs": [_run_document(result) for result in results],
                        "table": render_eval_table(scenario["name"], results, scenario),
                        "verdict": verdict(results)}
            print(json.dumps(document, indent=2, sort_keys=True))
        else:
            print(render_eval_table(scenario["name"], results, scenario))
            print()
            print(verdict(results))
        return 0
    finally:
        if arm is not None:
            if args.keep:
                print(f"kept: {scratch}")
            else:
                shutil.rmtree(scratch, ignore_errors=True)


def cmd_env(args) -> int:
    """Shell exports that make `chemchi` one revision's, in a tree of its
    own. The arm's worktree is kept, since the shell it is printed for goes
    on using it: `# to undo` names how to remove it."""
    scratch = SCRATCH / "env"
    if scratch.exists():
        shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    arm = Arm("arm", args.rev, scratch)
    arm.setup()
    tree = scratch / "tree"
    build_tree(playable()[0]["name"], tree)
    arm.use_tree(tree)
    print(f"# the {arm.label} arm ({args.rev}): {arm.directory}")
    print(f"# its tree: {tree}")
    if arm.added:
        print(f"# to undo: git worktree remove --force {arm.directory} && rm -rf {scratch}")
    print(arm.exports(tree))
    return 0


def cmd_run(args) -> int:  # noqa: C901, PLR0912, PLR0915
    scratch = SCRATCH / "run"
    if scratch.exists():
        shutil.rmtree(scratch)
    scratch.mkdir(parents=True)
    transcripts = scratch / "transcripts"
    trees = scratch / "trees"
    transcripts.mkdir()
    documents = []

    def say(message="", **kwargs):
        """Run progress and tables go to stdout, or to stderr when `--json`
        reserves stdout for the per-run document."""
        print(message, file=sys.stderr if args.json else sys.stdout,
              flush=True, **kwargs)

    before_rev, after_rev = args.before, args.after
    if before_rev is not None and after_rev is None:
        after_rev = "HEAD"
    arms = {}
    if before_rev is not None:
        arms["before"] = Arm("before", before_rev, scratch)
    if after_rev is not None:
        arms["after"] = Arm("after", after_rev, scratch)
    if not arms:
        arms["current"] = Arm("current", None, scratch)
    # Before the arms are made, so before their worktrees change the list: a
    # checkout outside the run that holds the after revision is what the base
    # arm found in #169, and the person decides whether to remove it.
    if "after" in arms:
        for note in exposed_checkouts(after_rev, scratch):
            say(note)
    # A SIGTERM (a timeout, a session that ends) would skip `finally` and leave
    # the arms' worktrees registered in this repository, and a stand-in
    # running: exit through it.
    install_sigterm_exit()
    try:
        for arm in arms.values():
            arm.setup()
        names = playable_names(args)
        if not names:
            say("no playable scenario: nothing with `messages` was found")
            return 1
        runs = args.runs or DEFAULT_RUNS.get(args.driver, 5)
        if args.driver == HEADLINE_DRIVER and not provider_keys():
            say("note: no API key in the person's opencode auth.json, so the opencode "
                "driver cannot sign in")
        for name in names:
            scenario = find_scenario(name)
            # A scenario named by its path still builds the tree its stem
            # names (see find_scenario).
            name = scenario["name"]
            say(f"{name}: {runs} run(s) per arm on {args.driver}, each in a tree of its "
                f"own under {trees / name}")
            results = []
            for label, arm in arms.items():
                for index in range(1, runs + 1):
                    # Every run gets a fresh tree: a run scored on, or seeing,
                    # an earlier run's drafts and started jobs measures nothing.
                    tree = trees / name / f"{label}-{index}"
                    info = build_tree(name, tree)
                    arm.use_tree(tree)
                    try:
                        with running_live_jobs(arm, tree, info,
                                               arm.root_env(tree, args.driver)):
                            result = drive(arm, args.driver, args.model, tree, scenario,
                                           args.timeout, transcripts, index)
                    except LiveJobError as exc:
                        raise SystemExit(str(exc)) from None
                    # The run is over: no stand-in outlives it, and the
                    # end-state checks see the tree it left.
                    result.scored(scenario, tree, arm.check_env(tree))
                    results.append(result)
                    say(f"{name} · {label} · {args.driver} run {index}: "
                        f"{'errored: ' + result.note if result.errored else 'scored'}")
                    for why in isolation_breaks(result.score):
                        say(f"  isolation break: {why}")
            # Every run of the scenario is finished: count the Candidates its
            # region leaves, on a copy of each tree, with the after arm's own
            # chemchi (the current arm's when there is one arm).
            counting_arm = arms.get("after") or arms.get("current") or next(iter(arms.values()))
            if "region" in scenario:
                counter = {"arm": counting_arm, "cache": {},
                           "scratch": scratch / "counts" / name,
                           "driver": args.driver}
                for result in results:
                    if not result.errored:
                        fill_region_counts(result, scenario, result.tree, counter)
                        if result.region_note:
                            say(f"  region: {result.region_note}")
            table = render_eval_table(name, results, scenario)
            verdict_text = verdict(results)
            if args.json:
                documents.append({"scenario": name,
                                  "runs": [_run_document(result) for result in results],
                                  "table": table, "verdict": verdict_text})
            else:
                say()
                say(table)
                say()
                say(verdict_text)
                say()
        if args.json:
            print(json.dumps(documents, indent=2, sort_keys=True))
        say(f"transcripts: {transcripts}")
    finally:
        for arm in arms.values():
            if not args.keep:
                arm.remove()
        if args.keep:
            say(f"kept: {scratch}")
        else:
            shutil.rmtree(scratch, ignore_errors=True)
    return 0


# --------------------------------------------------------------------------
# The benchmark: the reaction workflow on TS-tools' set (#257)
# --------------------------------------------------------------------------

def benchmark_code():
    """The benchmark's package, beside this runner. Imported when a
    `--benchmark` mode runs, so a copy of this file alone still runs every
    other mode (`test_the_scenario_runner_keeps_a_live_job_running` copies it
    that way)."""
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    from benchmark import listing
    return listing


def cmd_benchmark_list(args) -> int:
    """List the benchmark's set: every entry, its scope and its bond counts."""
    listing = benchmark_code()
    try:
        document = listing.load_set(args.set)
    except listing.SetError as exc:
        raise SystemExit(f"--benchmark: {exc}")
    if args.json:
        print(json.dumps(listing.listed(document), indent=1, sort_keys=True))
    else:
        print(listing.render_text(document))
    return 0


def cmd_benchmark_score(args) -> int:  # noqa: C901, PLR0912, PLR0915
    """Score finished run trees, or a bonds-level input, against the set."""
    listing = benchmark_code()
    from benchmark import arm as procedure
    from benchmark import scorer, store

    if not args.entry:
        raise SystemExit("--benchmark needs --entry RID (repeat it for more entries)")
    try:
        document = listing.load_set(args.set)
    except listing.SetError as exc:
        raise SystemExit(f"--benchmark: {exc}")
    by_id = {entry["id"]: entry for entry in document["entries"]}
    unknown = [rid for rid in args.entry if rid not in by_id]
    if unknown:
        raise SystemExit(f"--benchmark: the set has no entry {', '.join(unknown)}")
    bonds = None
    if args.bonds:
        try:
            bonds = scorer.read_bonds(args.bonds)
        except (OSError, ValueError) as exc:
            raise SystemExit(f"--benchmark: {exc}")
    if not args.score_tree and bonds is None:
        raise SystemExit("--benchmark needs --score-tree DIR or --bonds FILE")
    needs_tree = any(by_id[rid]["scope"] == "in" for rid in args.entry)
    if args.score_tree and needs_tree and not Path(args.score_tree).is_dir():
        raise SystemExit(f"--benchmark: {args.score_tree} is not a directory")

    stored = store.read(args.outcomes) if args.outcomes else []
    work = SCRATCH / "benchmark" / f"score-{os.getpid()}"
    arm = reader = None
    if args.score_tree:
        install_sigterm_exit()
        arm = Arm("benchmark", args.after, work)
        arm.setup(skill=False)
        # A kept Reaction folder reads its Candidates' `c<rank>/ec-G`; a
        # benchmark tree's own runs read the chain's root `ec-G` (#350).
        reader_type = (scorer.ReactionReader
                       if (Path(args.score_tree) / "step.json").is_file()
                       else scorer.Reader)
        reader = reader_type(arm, args.score_tree)
    results = []
    try:
        for rid in args.entry:
            entry = by_id[rid]
            finished = None
            siblings = [other for other in document["entries"]
                        if other["scope"] == listing.IN_SCOPE
                        and other["pair_key"] == entry["pair_key"]
                        and other["id"] != entry["id"]]
            if args.outcomes and reader is not None:
                finished = store.find(stored, entry["pair_key"],
                                      procedure.cgr_class(document, entry),
                                      args.score_tree, entry["id"])
            if finished is not None:
                result = {key: value for key, value in finished.items() if key != "tree"}
                result["resumed"] = True
            elif reader is not None:
                result = scorer.score_entry(entry, reader, args.score_tree,
                                            siblings)
            else:
                result = scorer.score_bonds(entry, bonds)
            if args.outcomes and finished is None:
                if entry["scope"] == listing.IN_SCOPE:
                    result["cgr"] = procedure.cgr_class(document, entry)
                store.append(args.outcomes, result, args.score_tree)
            results.append(result)
    finally:
        if arm is not None:
            arm.remove()
        # This mode's own directory only: a kept tree and the default store
        # belong to other invocations.
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)
    if args.json:
        print(json.dumps(scorer.document(results, args.score_tree or args.bonds),
                         indent=1, sort_keys=True))
    else:
        print(scorer.render_text(results))
    return 0


def cmd_benchmark_record(args) -> int:
    """Write the record and its JSON from the outcome store."""
    listing = benchmark_code()
    from benchmark import record

    if not args.outcomes:
        raise SystemExit("--benchmark --record needs --outcomes FILE")
    try:
        document = listing.load_set(args.set)
    except listing.SetError as exc:
        raise SystemExit(f"--benchmark: {exc}")
    facts, outcomes = record.read_store(args.outcomes)
    out = Path(args.out) if args.out else record_folder(args.set)
    markdown, data = record.write(document, outcomes, facts, out)
    print(f"wrote {markdown}")
    print(f"wrote {data}")
    return 0


def cmd_benchmark_arm(args) -> int:
    """Plan the procedure arm's runs, or play them on the person's binaries."""
    listing = benchmark_code()
    from benchmark import arm as procedure

    if args.arm == "agent":
        if args.dry:
            raise SystemExit("--benchmark --arm agent needs a driver, not --dry")
        return _benchmark_agent(args, listing, procedure)
    if args.arm != "procedure":
        raise SystemExit("--benchmark needs --arm procedure or --arm agent")
    if not args.dry:
        return _benchmark_procedure(args, listing, procedure)
    return _benchmark_plan(args, listing, procedure)


def _benchmark_plan(args, listing, procedure) -> int:
    """The procedure arm's runs, and the lines each would run."""
    from benchmark import scorer

    try:
        document = listing.load_set(args.set)
    except listing.SetError as exc:
        raise SystemExit(f"--benchmark: {exc}")
    by_id = {entry["id"]: entry for entry in document["entries"]}
    wanted = [rid.strip() for rid in (args.entries or "").split(",") if rid.strip()]
    unknown = [rid for rid in wanted if rid not in by_id]
    if unknown:
        raise SystemExit(f"--benchmark: the set has no entry {', '.join(unknown)}")
    cores = args.cores or procedure.physical_cores() or 1
    install_sigterm_exit()
    scratch = SCRATCH / "benchmark"
    work = scratch / f"dry-{os.getpid()}"
    arm = Arm("benchmark", args.after, work)
    arm.setup(skill=False, standins=False)
    try:
        drafts = procedure.Drafts(arm, work)
        if args.tree:
            return _benchmark_arm_tree(args, document, by_id, wanted, drafts, arm,
                                       scorer, cores)
        exploring = args.given == "explore"
        runs = (procedure.exploration_runs(document, wanted or None)
                if exploring else
                procedure.runs(document, wanted or None, args.given))
        print(f"# {len(runs)} {'exploration' if exploring else 'run'}"
              f"{'' if len(runs) == 1 else 's'}")
        for run in runs:
            print(f"# {'explore' if exploring else 'run'} {run['number']}: "
                  f"{' + '.join(run['smiles'])}")
            if run.get("serves"):
                print(f"#   serves {' '.join(run['serves'])}")
            folder = ("explore" if exploring else
                      "run" if args.given == "set" else "product")
            tree = SCRATCH / "benchmark" / "runs" / f"{folder}-{run['number']}"
            print("\n".join(procedure.exploration_lines(
                run, cores, str(tree), given=args.given)))
        return 0
    finally:
        arm.remove()
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)


def _benchmark_arm_tree(args, document, by_id, wanted, drafts, arm, scorer, cores) -> int:  # noqa: C901, PLR0913
    """A route Reaction folder's plan as `--dry --tree` prints it."""
    from chemchi.core import (pot_pools, pot_records,
                              pot_shared, pot_status)

    if not wanted:
        raise SystemExit("--benchmark --arm procedure --dry --tree needs --entries")
    tree = Path(args.tree)
    if not tree.is_dir():
        raise SystemExit(f"--benchmark: {args.tree} is not a directory")
    entry = by_id[wanted[0]]
    if entry["scope"] != benchmark_code().IN_SCOPE:
        raise SystemExit(f"--benchmark: {entry['id']} is out of scope")
    try:
        reaction = pot_records.read_candidates(tree)
    except pot_records.candidates.CandidatesFileError as exc:
        raise SystemExit(f"--benchmark: --tree needs a Reaction folder ({exc})")
    if not reaction.candidates:
        raise SystemExit("--benchmark: --tree's Reaction folder has no Candidate")
    print(f"# reaction {reaction.candidates[0]['rank']}: "
          f"{' + '.join(entry['smiles'])}")
    print(f"#   serves {entry['id']}")
    plan = pot_records.read_plan(tree)
    if plan is None:
        print("# no plan: run chemchi pot ts --plan-only first")
        return 0
    for name, entry in sorted((plan.pool or {}).items()):
        source = entry.get("source") if isinstance(entry, dict) else None
        if source in ("etkdg", "supplied"):
            print(pot_pools.pool_line(
                pot_pools.pool_summary(tree, name, source), name))
    for name, record in (plan.crest or {}).items():
        print(pot_status.crest_line(name, record))
    for grid in plan.grids:
        axes = ", ".join(
            f"{axis['atoms'][0]}-{axis['atoms'][1]} {axis['begin']:.3f}"
            f"->{axis['end']:.3f}" for axis in grid["axes"])
        print(f"grid {pot_shared.scan_folder_name(grid)}: start "
              f"{grid['start']} axes {axes}")
    return 0


def _benchmark_procedure(args, listing, procedure) -> int:
    """Play the procedure arm on the binaries the person names, storing each
    run's outcome as it lands and writing the record at the end."""
    from benchmark import record

    try:
        document = listing.load_set(args.set)
    except listing.SetError as exc:
        raise SystemExit(f"--benchmark: {exc}")
    by_id = {entry["id"]: entry for entry in document["entries"]}
    wanted = [rid.strip() for rid in (args.entries or "").split(",") if rid.strip()]
    unknown = [rid for rid in wanted if rid not in by_id]
    if unknown:
        raise SystemExit(f"--benchmark: the set has no entry {', '.join(unknown)}")
    try:
        binaries = procedure.resolve_binaries(
            {"orca": args.orca, "xtb": args.xtb, "crest": args.crest}, os.environ)
    except procedure.MissingBinaries as exc:
        raise SystemExit(f"--benchmark: {exc}")
    cores = args.cores or procedure.physical_cores() or 1
    limit_seconds = ((args.wall_limit if args.wall_limit is not None
                      else procedure.LIMIT_HOURS) * 3600.0)
    root = SCRATCH / "benchmark"
    work = root / f"procedure-{os.getpid()}"
    outcomes = Path(args.outcomes) if args.outcomes else root / "outcomes.jsonl"
    install_sigterm_exit()
    arm = Arm("procedure", args.after, work)
    arm.setup(skill=False, standins=False)
    created = []
    try:
        procedure.run_all(arm, root, document, binaries, cores, limit_seconds,
                          outcomes, wanted or None, created=created,
                          given=args.given,
                          development=args.development)
    finally:
        # A SIGTERM unwinds through here: stop the exploration command and
        # every job it started before the tree goes.
        procedure.stop_active()
        procedure.stop_run(arm, created, binaries)
        arm.remove()
        try:
            header, lines = record.read_store(outcomes)
            out = Path(args.out) if args.out else record_folder(args.set)
            markdown, data = record.write(document, lines, header, out)
            print(f"wrote {markdown}")
            print(f"wrote {data}")
        finally:
            if not args.keep:
                procedure.cleanup(root, outcomes, created, work)
    return 0


def _benchmark_agent(args, listing, procedure) -> int:
    """One agent run per reactant pair, scored per pair into the store, with
    the record written at the end of every invocation."""
    from benchmark import agent, record

    try:
        document = listing.load_set(args.set)
    except listing.SetError as exc:
        raise SystemExit(f"--benchmark: {exc}")
    chosen = [key.strip() for key in (args.pairs or "").split(",") if key.strip()]
    unknown = [key for key in chosen if key not in listing.pair_keys(document)]
    if unknown:
        raise SystemExit(f"--benchmark: the set has no reactant pair {', '.join(unknown)}")
    try:
        binaries = procedure.resolve_binaries(
            {"orca": args.orca, "xtb": args.xtb, "crest": args.crest}, os.environ)
    except procedure.MissingBinaries as exc:
        raise SystemExit(f"--benchmark: {exc}")
    cores = args.cores or procedure.physical_cores() or 1
    limit_seconds = ((args.wall_limit if args.wall_limit is not None
                      else procedure.LIMIT_HOURS) * 3600.0)
    model = args.model or (HEADLINE_MODEL if args.driver == HEADLINE_DRIVER
                           else SECOND_MODEL)
    root = SCRATCH / "benchmark"
    work = root / f"agent-{os.getpid()}"
    outcomes = Path(args.outcomes) if args.outcomes else root / "outcomes.jsonl"
    driver = args.driver
    install_sigterm_exit()
    arm = Arm("agent", args.after, work)
    arm.setup(skill=True, standins=False)
    created = []
    try:
        agent.run_all(
            arm, root, document, binaries, cores, limit_seconds, outcomes,
            pairs=chosen or None, driver=driver, model=model,
            api={"command": driver_command, "session": session_id,
                 "asks": ends_on_question,
                 "texts": lambda name, text: score_events(name, text)[1],
                 "answer": DEFAULT_ANSWER},
            facts=procedure.facts(binaries, cores, limit_seconds,
                                  driver=f"{driver} ({model})"),
            created=created)
    finally:
        # A SIGTERM unwinds through here: stop the exploration command and
        # every job it started before the tree goes.
        procedure.stop_active()
        procedure.stop_run(arm, created, binaries)
        arm.remove()
        try:
            header, lines = record.read_store(outcomes)
            out = Path(args.out) if args.out else record_folder(args.set)
            markdown, data = record.write(document, lines, header, out)
            print(f"wrote {markdown}")
            print(f"wrote {data}")
        finally:
            if not args.keep:
                procedure.cleanup(root, outcomes, created, work)
    return 0


def _benchmark_built_failure(entry: dict, drafts: dict):
    """The drafts' total charge or a draft's multiplicity, read from its own
    input, against the entry's: named, never corrected. The charge is the two
    partners' sum, so an ion pair is one entry's charge."""
    total = sum(drafts[name].charge for name in ("A", "B"))
    if total != entry["charge"]:
        return f"built failed: charge {total} (chemchi) vs {entry['charge']} (set)"
    for name in ("A", "B"):
        draft = drafts[name]
        if draft.mult != entry["multiplicity"]:
            return (f"built failed: {draft.smiles}: multiplicity {draft.mult} "
                    f"(chemchi) vs {entry['multiplicity']} (set)")
    return None


def cmd_benchmark(args) -> int:
    if args.list:
        return cmd_benchmark_list(args)
    if args.score_tree or args.bonds:
        return cmd_benchmark_score(args)
    if args.record:
        return cmd_benchmark_record(args)
    if args.arm:
        return cmd_benchmark_arm(args)
    raise SystemExit("--benchmark needs a mode: --list, --score-tree, --bonds, --record "
                     "or --arm")


# --------------------------------------------------------------------------
# The command line
# --------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run.py", description="play the skill scenarios and score them",
        epilog="The numbers gate nothing: tests gate landing.")
    parser.add_argument("scenarios", nargs="*", help="scenario names (default: every playable one)")
    parser.add_argument("--before", metavar="REV", help="the revision before the fix (own worktree)")
    parser.add_argument("--after", metavar="REV", help="the revision after the fix (default: HEAD)")
    parser.add_argument("--driver", choices=(HEADLINE_DRIVER, SECOND_DRIVER),
                        default=HEADLINE_DRIVER,
                        help=f"the agent: opencode with {HEADLINE_MODEL} (the headline), "
                             f"or claude {SECOND_MODEL}")
    parser.add_argument("--model", help="override the driver's model")
    parser.add_argument("--runs", type=int,
                        help=f"runs per arm (default: {DEFAULT_RUNS[HEADLINE_DRIVER]} on the "
                             f"headline driver, {DEFAULT_RUNS[SECOND_DRIVER]} on Claude)")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                        help=f"seconds per turn, after which the run is errored "
                             f"(default: {DEFAULT_TIMEOUT})")
    parser.add_argument("--list", action="store_true", help="list the scenarios and their state")
    parser.add_argument("--check", action="store_true",
                        help="check every scenario's commands and flags against the checkout's "
                             "parser, starting nothing")
    parser.add_argument("--trees", action="store_true",
                        help="build every playable scenario's tree and check it, starting no agent")
    parser.add_argument("--benchmark", action="store_true",
                        help="measure the reaction workflow on TS-tools' reaction set "
                             "(--list, --score-tree, --dry, --record: see the README)")
    parser.add_argument("--set", metavar="FILE",
                        help="with --benchmark: read another set file, for tests")
    parser.add_argument("--score-tree", metavar="DIR",
                        help="with --benchmark: score one finished reaction folder")
    parser.add_argument("--entry", action="append", default=[], metavar="RID",
                        help="with --benchmark: the set entry to score (repeatable)")
    parser.add_argument("--outcomes", metavar="FILE",
                        help="with --benchmark: the outcome store (one JSON line per run)")
    parser.add_argument("--bonds", metavar="FILE",
                        help="with --benchmark: score a JSON with elements, rc and pc bonds "
                             "in place of --score-tree")
    parser.add_argument("--record", action="store_true",
                        help="with --benchmark: write the record and its JSON from --outcomes")
    parser.add_argument("--out", metavar="DIR",
                        help="with --benchmark: where the record goes "
                             "(default: docs/skill-evals/benchmark, or "
                             "benchmark/<set>/ for another set)")
    parser.add_argument("--arm", choices=("procedure", "agent"),
                        help="with --benchmark: whose lines to plan or run")
    parser.add_argument("--given", choices=("set", "product", "explore"),
                        default="set",
                        help="with --benchmark --arm procedure: how the arm is given "
                             "the reaction: the mapped set (set, the headline), the "
                             "product alone (product), or two partners explored from "
                             "scratch (explore)")
    parser.add_argument("--development", action="store_true",
                        help="with --benchmark --arm procedure: label the record a "
                             "development line, for a set whose results were looked "
                             "at before the run")
    parser.add_argument("--dry", action="store_true",
                        help="with --benchmark --arm: print the lines, starting no binary")
    parser.add_argument("--entries", metavar="R4,R75",
                        help="with --benchmark --arm: the entries, comma-separated")
    parser.add_argument("--pairs", metavar="KEY,KEY",
                        help="with --benchmark --arm agent: the reactant pairs, "
                             "comma-separated")
    parser.add_argument("--cores", type=int,
                        help="with --benchmark --arm: the machine's physical cores")
    parser.add_argument("--orca", metavar="PATH",
                        help="with --benchmark --arm: the ORCA binary "
                             "(default: $CHEMCHI_ORCA)")
    parser.add_argument("--xtb", metavar="PATH",
                        help="with --benchmark --arm: the real xtb "
                             "(default: $CHEMCHI_XTB)")
    parser.add_argument("--crest", metavar="PATH",
                        help="with --benchmark --arm: the CREST binary "
                             "(default: $CHEMCHI_CREST)")
    parser.add_argument("--wall-limit", type=float, metavar="HOURS",
                        help="with --benchmark --arm: the wall-clock limit per run, "
                             "in hours (default: 12)")
    parser.add_argument("--score", metavar="FILE",
                        help="score one recorded event stream and print the four numbers")
    parser.add_argument("--recorded", action="append", default=[], metavar="ARM=FILE",
                        help="a recorded run for an arm (repeatable): print the table and the verdict")
    parser.add_argument("--scenario-file", metavar="FILE", help="the scenario for --score/--recorded")
    parser.add_argument("--tree", metavar="DIR",
                        help="the tree the end_state checks run in, or the one "
                             "--benchmark --arm --dry decides from")
    parser.add_argument("--env", metavar="REV", help="print shell exports for one revision's arm")
    parser.add_argument("--keep", action="store_true", help="keep the scratch trees and transcripts")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    return parser


def parse_recorded(values: list) -> list:
    items = []
    for value in values:
        arm, _, path = value.partition("=")
        if not path:
            raise SystemExit(f"--recorded wants ARM=FILE, got {value!r}")
        items.append({"arm": arm, "file": path})
    return items


def main(argv: list) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.benchmark:
        return cmd_benchmark(args)
    if args.list:
        return cmd_list(args)
    if args.check:
        return cmd_check(args)
    if args.trees:
        return cmd_trees(args)
    if args.score:
        return cmd_score(args)
    if args.recorded:
        args.recorded = parse_recorded(args.recorded)
        return cmd_recorded(args)
    if args.env:
        args.rev = args.env
        return cmd_env(args)
    if args.model is None:
        args.model = HEADLINE_MODEL if args.driver == HEADLINE_DRIVER else SECOND_MODEL
    return cmd_run(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
