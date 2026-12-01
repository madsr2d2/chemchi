# Working in this repository

chemchi watches and queries ORCA jobs, and the standalone xtb and CREST runs
beside them: a Textual TUI for a person and `chemchi <command>` for agents,
built on one parser (`core/parser.py`) and one report model
(`core/report.py`). `README.md` is the front door and `docs/` the manual; this file has the rules.
Work is tracked as GitHub issues (`docs/agents/issue-tracker.md`).

## Tests

```bash
HERDR_ENV=0 .venv/bin/python tests/run_all.py --harness   # every suite: last line "0 failure(s)"
.venv/bin/ruff check .                                    # lint and the function-size ratchet: "All checks passed!"
.venv/bin/mypy                                            # the type checker over core and cli: "Success: no issues found in 123 source files"
.venv/bin/python tools/annotations.py                     # "0 unannotated public parameters in 123 modules under src/chemchi/core and src/chemchi/cli"
.venv/bin/python tools/reachability.py                    # "0 unreachable definitions in 162 modules under src/chemchi"
.venv/bin/python tools/issue_references.py                # "0 issue or plan-code references in comments and docstrings of 162 files under src/chemchi"
```

`mypy`, `ruff`, `annotations`, `reachability` and `issue_references` run both
in CI (on Python 3.11 and 3.15) and in the pre-commit hook; the suites run in
CI only. `ruff`'s
`C901`, `PLR0912`, `PLR0913` and `PLR0915` hold a function to the complexity,
branch, argument and statement limits. A function already over one carries a
`# noqa` for that rule on its `def` line; that baseline only shrinks, so a new
function fits the limits, and `RUF100` fails a suppression that is no longer
needed.

`tests/run_all.py` discovers `tests/test_*.py` by name, so a new test file
needs no registration, and runs each as its own process in a fixed order. It
ends with one total `N failure(s)` line and a matching exit status; a file
that fails does not stop the files after it. `--harness` adds
`tests/test_harness.py` last; without it the harness suite is left out. Name
patterns, `--fast`, `--jobs N` and `--shuffle SEED` pass through to each file.
A pattern runs only in the files where it matches, and a pattern that matches
nothing fails the run. A pattern that only the harness holds, given without
`--harness`, fails and says to pass it.

`--shuffle SEED` runs each file's selection in that seed's order and prints
the seed. No test may depend on the order the tests run: the full suite passes
under any seed, and a test that needs a tree another test builds declares that
tree as a shared fixture.

Each test file runs its tests over worker processes by default: the smaller of
8 and the machine's CPU count, each worker with its own cache, state, config
and temporary folders. `--jobs N` or `CHEMCHI_TEST_JOBS=N` sets the count:
lower it while a real ORCA job needs the cores, and use `--jobs 1` to rule
parallelism in or out. A failed test is never retried, and a dead worker fails
its test by name.

`--fast` runs a file's fast tier: every test except the ones on the file's
slow list, `SLOW_TESTS` beside the test list at its bottom, plus every test a
name on the command line selects (`--fast NAME`). A full run fails any test
over the 100-process line that is not on that list; `--fast` and a named
selection do not apply that check. The line counts the processes a test starts
itself, not its children's, so a test that drives many processes through one
child goes on the slow list by hand.
`tests/test_harness.py` declares no slow list and refuses `--fast` with the
reason; `tests/run_all.py --fast --harness` refuses the same way.

Three test conditions are environment variables the package reads, so they
reach a child process as they reach this one. `CHEMCHI_MACHINE_CPUS` and
`CHEMCHI_MACHINE_MEMORY_MB` replace the machine the input check detects (an
unset or unparseable value detects as it does without them).
`CHEMCHI_TEST_LIVENESS` names a JSON file holding `{"alive": [directory, ...],
"starts": {directory: epoch_seconds_or_null}}`; while it is set, that file is
the `test` liveness probe, and with it unset there is no `test` mode. Tests
use them through `declared_machine()` and `liveness_file()` in
`tests/support/fixtures.py`; nothing patches the package to set them.

`tests/test_harness.py` is not run for every change. Run it before landing a
change to `docs/skill-evals/`, or to `src/chemchi/cli/` (what a command
accepts or prints, which the harness drives). The other files run for every
change.

Every test is black-box or internal. A black-box test sends argv in and checks
the exit code, standard output, standard error and the files on disk; a test
that touches a package object or function in this process, or starts the
package from its source in a child process, is internal. Each
file declares `BLACK_BOX_TESTS` beside `TESTS`, holding its black-box tests;
every other listed test is internal. `tests/run_all.py --conformance` (passed
through to each file) runs only those tests, against the executable
`CHEMCHI_TEST_EXECUTABLE` names, and refuses to start without that variable.
In that mode the runner fails a black-box test in which any frame under
`src/chemchi` executes in the test process, naming the test and the package
function, and fails one that starts `-m chemchi`, `chemchi.cli` or an
`import chemchi` itself instead of the executable; the 100-process check does
not apply. Neither check sees a read of a package constant, so the list is
kept to tests that read none. A test that only qualifies
because a module constant is patched around its command stays internal.

During a ticket, run the fast tier and the tests named for what the ticket
touches; on a ticket set's final commit, run `tests/run_all.py --harness`.

Each file runs its tests from the explicit list at its bottom; a test not in
that list never runs. Each run prints its slowest tests and their total before
the summary line, which is where to read what a suite costs. Across the test
files, the only top-level name defined in more than one is `TESTS`,
`SLOW_TESTS` or `BLACK_BOX_TESTS`. The runner scaffolding, the environment and
the fixtures a second file needs live in `tests/support/` (`runner.py` and
`fixtures.py`), so no test file is also a library.

Textual's `Pilot` mouse helpers hand events to the screen directly and skip
`App.on_event`, so a test of App-level mouse handling delivers its events
through `app._driver.process_message(...)`, as `from_the_terminal` in
`test_a_scroll_of_the_jobs_list_stands_against_the_opening` does. A wheel
scroll is four event classes: `MouseScrollUp`, `MouseScrollDown`,
`MouseScrollLeft`, `MouseScrollRight`.

## Rules

- **RDKit is a declared dependency, not an extra.** The chemistry code lives
  in `build/`, so the boundary between parsing/route logic and RDKit is
  explicit; it is an organizational boundary, not an install one. Textual
  belongs to `tui/`.
- **Imports run one way**: the root package, then `core` and `build`, then
  `shared`, then `cli` and `tui` beside each other, then `__main__` and
  `validate` (ADR 0054); `tests/test_layers.py` fails on an import, lazy or
  not, that goes the other way or closes a cycle.
- **A TUI task starts in the module that owns the behaviour**: the
  application is `tui/app.py` (the widgets, painting, and the `@work` scan
  thread with its `call_from_thread`), the jobs list is `tui/jobslist.py` (its
  state and its rows), the row layout is `tui/jobtree.py` (the pure,
  terminal-free row builder), the scan's decisions -- which job is read in full
  and in what order, which gets the cheap status, which is released, when the
  cache is saved, a discovery's new-and-gone diff, the opening facts and the
  scan-cost document -- are `tui/scan.py`, an agent's `chemchi focus` request
  (its check, the wait and rediscovery, the picks and the answer) is
  `tui/focus.py`, the view document the TUI publishes is `tui/viewdoc.py`, the
  geometry pane's edit session is `tui/editsession.py` (the shown geometry,
  the picks, the group, the pending QM-region change, the pending edits, the
  back-out order, the pair state and what `w` writes), and the pair view's
  layout is `tui/pairview.py` (the two molecules' turn and their 4 Å shift).
  Every one of these but the application imports no Textual, so each is tested
  with no terminal. The terminal-free geometry renderer is in
  `chemchi.shared` (`geometry_text`), where the command tier and the TUI both
  reach it. The panes render the snapshot a scan thread publishes for a job
  (`Job.publish`, ADR 0055), never the job while a scan holds it.
- **chemchi is a general ORCA tool.** No project's paths, job names or
  chemistry go into the package or the shipped skill
  (`test_the_skill_is_general`), and every imaginary frequency is shown.
- **Tests never read real jobs and never start ORCA**; they build synthetic
  trees and use a stand-in ORCA. Anything that starts the TUI sets
  `HERDR_ENV=0`, or it draws over the pane it runs in. Manual runs set
  `XDG_CACHE_HOME`, `XDG_STATE_HOME` and `XDG_CONFIG_HOME` to scratch
  directories, so they never read the person's cache or settings, or steer
  the person's TUI. A test or manual run that invokes `chemchi skill install`
  or `chemchi skill --check` also sets `HOME` to a scratch directory, or
  passes `--project <temp>`: the installed skill's default target is under
  `HOME`, which the XDG directories do not cover, and `skill install` prunes
  the `*.md` files the package does not ship.
- **No part of ORCA, xtb or CREST ships, and nothing fetches one.** No binary,
  no vendored module, no downloader, in the package, the tests, a container
  recipe or an install helper: the ORCA licence (§3a) forbids making the
  software available to third parties, and chemchi stays clean by execing the
  copy the person installed.
- **A real ORCA output never enters the repository.** No fixture, example,
  README sample, skill file or committed dataset taken from a real job: the
  licence calls that DATA and requires any software using it to carry its
  conditions (§1e, §3e). No ORCA manual text is copied either, since §1c puts
  the documentation inside the licence. Real logs stay outside the repository.
- **Never start, stop or signal a real ORCA job** unless the person asked for
  that job.
- **The skill is package data** (`src/chemchi/skill/`): every file in it is
  package data, `reference.md` is generated from argparse. An `chemchi …`
  command there is run by one of three tests: `test_the_skill_examples_run`
  runs every line in a fenced block with the exit code it states,
  `test_every_inline_skill_command_passes_argument_checking` runs every
  backticked inline span past argument checking, and
  `test_the_skill_sequences_play_in_order` plays every fenced block whose info
  string is `sh sequence` (`mkdir`, `cd` and `chemchi …` lines, `# exit N` for
  a stated refusal) line by line in an empty folder. A command sequence whose
  order matters is written as such a block, not as separate spans. An
  illustrative span either writes its placeholders, which `_SKILL_PLACEHOLDERS`
  fills (a sequence has its own table, `_SEQUENCE_PLACEHOLDERS`, and writes a
  literal value such as a SMILES in quotes, where it is not filled), or goes into
  `_SKILL_EXCLUDED` with the reason it cannot run. A new command must be
  named in the skill's prose (`test_the_skill_names_every_command`). Scenario
  evaluations live in `docs/skill-evals/`; update them when the skill's
  workflow changes.
- **JSON documents are a contract**: never change an existing key set or
  `REPORT_SCHEMA` without meaning to (`test_report_keys_are_stable`); adding
  a report key bumps `REPORT_SCHEMA`, as the schema history in
  `docs/json-contract.md` says.
- **A record derived from a plan answers to the Candidate whose signature it
  carries.** A step's `step.json` holds its partners, Candidates, consent,
  pools, plan, reference and parent. Its `plan` section is the consent: its
  `grids` are the work a `pot ts` may start, and `pot ts --plan-only` prints
  that consent. The plan names the set signatures of the Candidates it was
  made from, so a `pot propose` that writes another set drops it and the next
  `pot ts` replans; the reference names each pool's identity, so a changed
  pool measures it again. A start and its grid belong to one Candidate, named
  by its Bond-change set's signature: a start's folder and its plan entry
  carry that set, never geometry alone, and a grid names its start, so two
  Candidates with the same changed heavy bonds and different H bonds never
  share a folder or an answer. A grid is identified by its start and its
  ordered Drivers, and nothing a grid holds is shared between Candidates. A
  record answers to the Candidate in the document whose signature it
  carries. A record whose signature the document no longer names, such as a
  grid an earlier, wider plan left under `grids/`, is still read and shown,
  answering to no Candidate, because an orphaned saddle is real work. A plan
  built from the document holds no grid for it, so a replan starts no new
  work for it. A new record kind or a new reader is checked against this
  rule.
- **A ticket states what it removes or replaces.** Every ticket says what
  code, tests, skill text or README text it deletes or replaces; "nothing" is a
  permitted answer and is stated. A removal considered and declined is part of
  the ticket, not left implicit.
- **The old name lives in one module.** `core/legacy.py` holds the name that job
  folders written before the rename carry in their provenance headers and CREST
  flags line, and every reader of those accepts it; every writer writes the
  current name. `tests/test_legacy_names.py` is the one test file that spells
  it. Nothing else falls back to it: not an environment variable, an `.env`
  file, an XDG directory or an installed skill.
- **A comment gives the present reason and cites neither a ticket nor a plan
  code.** A comment or docstring explains why the code is the way it is now; it
  does not narrate what the code used to do, name the issue that changed it or
  cite a plan decision by its code. `tools/issue_references.py` fails on each,
  and a test in `tests/test_docs.py` refuses a plan code anywhere in the public
  tier. It may cite an ADR whose record holds the reason, and
  `test_adr_citations_and_numbers_are_sound` holds every citation to exactly
  one ADR file.
- **Before changing code that `docs/adr/INDEX.md` lists, read the ADR it
  names.** The index maps each code site that cited an ADR before citations left
  the code to that ADR, and `test_the_adr_index_points_at_code_that_exists` fails
  on a row whose file, symbol or ADR file is gone.
- The `--help` blocks in `docs/commands.md` are pasted at `COLUMNS=90` under
  Python 3.11 or 3.12 (ADR 0057): from 3.13 argparse renders them differently.
- **Work lands on `master` when green**: feature work, including a
  multi-ticket spec, merges to `master` when its tests pass; a pull request is
  opened only when the person asks for one.
- **A behaviour change that changes what a `GLOSSARY.md` term means updates
  that entry**, so term drift is caught in review.
- **The TUI tests are self-contained by design**: each builds its own app and
  driver, so their shared scaffolding is the convention, not duplication.
- **Tests assert at the seam.** A test asserts the highest observable that can
  see the behaviour — a command's output, an event, the cache file, the
  widget's public API. Where only a private can see a real invariant
  (thread-safety, repaint economy, import purity), the test pins that
  invariant, not a shape, and says why no observable would do. The tell to
  reject: a test that breaks on a refactor that preserved behaviour.

## Adding a command

A command is one module in `src/chemchi/cli/commands/`, named after the
command. It holds its name, help line and example; a function that adds its
arguments; its handler; and two declared facts — whether it takes a JOB and
whether it is refused on a remote root. Its handler reads its flags in one
first step, does the work and returns a `Result` (the JSON document, the text
lines and the exit code); the shared emitter prints it, so no handler tests
`--json` or writes to standard output. Register the module's `COMMAND` in
`COMMANDS` in the package's `__init__.py`, at the place the command's `--help`
entry belongs. Add its entry to the matrix in `tests/compare_trees.py`, so the
base-versus-branch comparison runs it and the freshness test keeps the table
equal to `COMMANDS`. Name the command in the skill's prose
(`src/chemchi/skill/`), and paste its block into `docs/commands.md`, from
`--help` at `COLUMNS=90`.

## Agent skills

### Issue tracker

Issues and specs live as GitHub issues (via `gh`). Read one with
`gh issue view <n> --json number,title,body,labels,comments`: the plain
`gh issue view <n>` form errors on the deprecated Projects-classic field, so
always pass `--json`. See `docs/agents/issue-tracker.md`.

### Triage labels

The five canonical triage roles, label strings equal to their names. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
