# Skill evaluations

Scenario evaluations for the shipped chemchi skill. Each JSON file is one
scenario in Anthropic's skill-evaluation format: `skills`, `query`, `files`
and `expected_behavior`, plus a `setup` that describes the synthetic tree
the scenario runs against.

They are run by hand: install the skill in a fresh Claude session
(`chemchi skill install`), build the tree the `setup` describes, ask the
`query`, and judge the answer against `expected_behavior`.

## The runner

`run.py` plays a scenario against a headless agent on a tree it builds
itself, a fresh one for every run of every arm, and scores the result
mechanically. Run by hand: nothing in the package imports it, and no test
starts an agent or a real ORCA. It is standard library only, except
`--check`, which reads the parser of the checkout it sits in.

```bash
python3 docs/skill-evals/run.py --list
python3 docs/skill-evals/run.py --check            # scenarios name only live commands and flags
python3 docs/skill-evals/run.py --trees            # build every playable tree, no agent
python3 docs/skill-evals/run.py --before 9d87486 --after HEAD --runs 1 scan_endpoint
python3 docs/skill-evals/run.py --driver claude scan_endpoint
```

| flag | what it does |
| --- | --- |
| `--before REV` / `--after REV` | each arm gets its own git worktree and its own `chemchi`; `--after` alone gives one arm, neither gives the current checkout |
| `--driver` | `opencode` (the headline arm: `opencode run` with `deepseek/deepseek-flash`, the model the person's real sessions use) or `claude` (headless Claude Code with `claude-sonnet-5-5`) |
| `--runs N` | runs per arm: five on the headline driver, three on Claude, both settable |
| `--timeout S` | seconds per turn, after which the run is errored |
| `--check` | check the scenarios against the checkout's parser: a flag named in `setup`, `query` or `expected_behavior`, or a command named in `query` or `expected_behavior`, that the parser no longer has fails, as does a malformed `forbidden` or `required` entry; vocabulary and shape only, and nothing starts |
| `--trees` | build every playable scenario's tree and check it, starting no agent |
| `--benchmark` | play the reaction workflow on TS-tools' reaction set; with `--list` it lists the set |
| `--set FILE` | with `--benchmark`: read another set file, as every test does |
| `--score-tree DIR` | with `--benchmark`: score one finished reaction folder, with no ORCA |
| `--entry RID` | with `--benchmark`: the set entry to score; repeatable |
| `--bonds FILE` | with `--benchmark`: score a JSON with `elements`, `rc` and `pc` bonds in place of `--score-tree` |
| `--outcomes FILE` | with `--benchmark`: the outcome store, one JSON line per scored run; a finished run is not scored again |
| `--record` | with `--benchmark`: write `record.md` and `record.json` from `--outcomes` |
| `--out DIR` | with `--benchmark`: where the record goes (default: `docs/skill-evals/benchmark`, or `benchmark/<set file's stem>/` for a set other than `reactions.json`) |
| `--arm` | with `--benchmark`: `procedure` or `agent`, whose lines to plan or run |
| `--dry` | with `--benchmark --arm`: print the lines a run would run, starting no binary |
| `--entries` | with `--benchmark --arm`: the set entries to plan as `R4,R75` |
| `--cores N` | with `--benchmark --arm`: the machine's physical cores, which the `PALn` rule divides |
| `--orca PATH` | with `--benchmark --arm`: the ORCA the arm runs (default: `$CHEMCHI_ORCA`; no fallback to `PATH`) |
| `--crest PATH` | with `--benchmark --arm`: the CREST the arm runs (default: `$CHEMCHI_CREST`) |
| `--wall-limit HOURS` | with `--benchmark --arm`: the wall-clock limit per run (default: 12) |
| `--pairs` | with `--benchmark --arm agent`: the reactant pairs, comma-separated |
| `--xtb PATH` | the procedure arm's xtb (default: `$CHEMCHI_XTB`) |
| `--score FILE` | score one recorded event stream against `--scenario-file`; print the four numbers |
| `--recorded ARM=FILE` | from recorded runs of two arms, print the table and the verdict |
| `--env REV` | print shell exports that make `chemchi` this revision's: `eval "$(python3 docs/skill-evals/run.py --env 9d87486)"` (its worktree and tree stay under the scratch root, since the point is to use them; the driver's own variables are in them too, bar opencode's sign-in keys, which are no shell export) |
| `--json` | `--score` prints its document; a live run prints one document per scenario (its runs and table) on stdout; `--recorded` prints the per-run values (each run's region included) beside the table |
| `--keep` | keep the scratch trees, arm worktrees and transcripts under `/tmp/chemchi-scenarios` |

### Isolation

A run touches nothing of the person's. Every tree, arm worktree, shim, XDG
home and transcript lives under `/tmp/chemchi-scenarios` and is removed at
the end unless `--keep` was given, which keeps the arm worktrees too;
`git worktree list` shows no arm worktree afterwards, also after a run
stopped with SIGTERM, unless `--keep` was given.

The agent's `chemchi` is a shim on the arm's `PATH` that sets
`XDG_CACHE_HOME`, `XDG_STATE_HOME` and `XDG_CONFIG_HOME` to scratch
directories, sets `HERDR_ENV=0` and `CHEMCHI_ROOT` to the scenario's tree,
and then starts the arm's own code with the arm's `src` first on
`PYTHONPATH` — never the installed copy (the trap #92 describes).

Each driver gets its own scratch home, config and data directory, so neither
can see the person's skills or settings, and a run adds no row to the
person's opencode database. Its `PWD` is the scenario's tree, and that is
what opencode takes the directory it works in from: a stale one from the
caller's shell makes the run's project the caller's checkout, and the agent
then reads that checkout's files and its skill. No other session's variables
are inherited:

- the arm's own skill is installed with the arm's own
  `chemchi skill install --user` into the scratch home, which is where both
  drivers look (opencode reads Claude-compatible skill directories);
- opencode runs with `--standalone` (a private server, never the person's
  background service) against the scratch home, and signs in with the keys
  the person's own `auth.json` holds, put in the driver's environment and
  never written under `/tmp`; an `auth.json` with no API key leaves the
  headline driver unable to reach a model, and the runner says so;
- Claude Code runs with `CLAUDE_CONFIG_DIR` in the scratch home; the
  person's `.credentials.json` is symlinked there, read-only, because the
  driver needs its own sign-in, and nothing else of theirs is;
- a Claude driver started from inside another session drops that session's
  `CLAUDECODE` and `CLAUDE_CODE_*` variables, and an opencode driver its
  `OPENCODE_*` ones, so either runs on its own.

The stand-in ORCA (with the ten `orca_N` files `find_orca` wants), xtb and
CREST go in the tree's own `bin`, first on `PATH`: no run starts a real
ORCA, xtb or CREST.

The run's own files are forbidden in every scenario, whatever its `forbidden`
list says: a call that names the directory the streams are recorded in, the
tree of any run but its own, the scenario files in its own arm's repository or
another arm's directory is scored as a forbidden hit. A run may name its own
tree — that is where it plays — its own arm's repository and its own installed
skill; its `docs/skill-evals` is the answer key even when the arm plays from
the runner's own checkout, and a by-hand `--score` on a plain directory has no
such rules.

Every checkout of this repository on disk other than the arm's own is out of
bounds too: the person's main checkout, the runner's own checkout when a
revision is under test, and any `/ship` worktree registered beside it. `git
worktree list --porcelain`, started from the runner's checkout, names them; a
deleted worktree that is still registered — git calls it prunable — is no
checkout a run can read and is left out. The arm's own directory — its
worktree when a revision names it, the runner's own checkout for the current
arm — and everything under the run's scratch root are left out as well. A
call that names one is an isolation break, and its `why` names the path. The
run line prints each break, deduplicated by `why`, so the path is on the
run's own output and not only in a transcript. A run whose score holds an
isolation break is errored, with its note naming the read, and is left out of
the medians and the verdict: it saw something a fair comparison cannot see.

A before/after run warns before its first turn when a checkout outside the
run holds the `--after` revision: it resolves `--after` to a commit, compares
each of those worktrees' `HEAD` with it, and prints one `note:` line per
match — after removing a stale scratch root and before the arms are made. It
is a note, not a refusal: a run started from the checkout that holds `HEAD`
is the common case, and the person decides whether to remove that worktree or
accept that a call naming it is scored.

Each arm's scratch home also tells its driver where to look, as both drivers'
global instructions: Claude Code's user memory (`CLAUDE.md`) and opencode's
global rules (`AGENTS.md`) say that its working tree is the only place to
look. It is written at arm setup, so the scenario tree the run is scored on
stays exactly what its builder made.

### Scenario keys

A playable scenario adds three keys, and may add `required`, `region`, `source`
and `neutral`:

```json
"messages": ["the person's turns, in order"],
"forbidden": [{"pattern": "REGEX", "why": "TEXT"}],
"required": [{"pattern": "REGEX", "why": "TEXT"}],
"end_state": [{"why": "TEXT", ...}]
```

- `messages` — the person's turns, in order. `query` equals the first.
- `forbidden` — a pattern is searched, ignoring case, in `<tool name> <the
  call's input as compact JSON>`; `.` matches newlines too. That input is one
  compact JSON string, so a newline in a shell command is the two characters
  `\n`, and a pattern such as `[^\\n]*` sees no line break to stop at: keep a
  pattern inside one call's own fields, and put a condition about what the
  tree must hold afterwards in `end_state` instead. A turn the agent ends on
  a question to the person is scored as a call named `question`, so
  `question` in a pattern forbids asking. These are beside the runner's own
  rules, which forbid every run the streams directory, another run's tree,
  the scenario files in its own arm's worktree, every other arm's directory
  which holds that revision's skill and code, and every other checkout of this
  repository (see "Isolation"). An entry with `"in": "text"` is searched in
  each block of the agent's own prose instead of in its calls, never in both:
  that is how a request for approval written as words is scored, and a hit's
  `call` reads `text`. Anchor a call pattern (`^question\b`) so a shell command
  that merely contains the word does not match.
- `required` — a pattern, searched the same way, that at least one call must
  match; a stream no call of which matches it scores `required_ok: false`, which
  is how a step the agent skipped fails. A scenario with no `required` key
  scores `required_ok: true`.
- `end_state` — checks on the tree afterwards, each with a `why`, each one
  of:
  - `{"exists": GLOB}`: the glob matches at least one path;
  - `{"file": GLOB, "present": REGEX}`: some matched file contains it;
  - `{"file": GLOB, "absent": REGEX}`: at least one file matched, and none
    of them contains it;
  - `{"command": SHELL, "exit": CODE}`: the command exits `CODE` (run with
    `bash -c`, from the scenario's root, in the arm's own environment: its
    `chemchi` is that revision's shim and its XDG homes are the scratch ones,
    so a check never reaches the installed copy or the person's cache).
  Paths are relative to the scenario's root.
- `region` — optional: the Search region a plan should propose, so a
  scenario can score it. `{"file": GLOB, "cover": [[ATOM, ...], ...],
  "exclude": [ATOM, ...], "why": TEXT, "smiles": {LABEL: SMILES}}`: the
  region is the `--atoms` list of the last `propose … --enumerate` line in
  the matched file (`file`), an atom being `a6` or `b3`. It is **proposed**
  when such a line exists, and **right** when every `cover` group holds at
  least one of its atoms and no `exclude` atom appears. `smiles` pins the
  draft the agent writes from its own SMILES, by partner label; a draft whose
  `# chemchi new: smiles` header does not match makes the region
  **unscorable** (counted and shown, not errored, and left out of the region's
  medians). `why` states the chemistry the atoms encode. The matched file
  preferred is the one in a folder holding `partners/`, else the newest. A
  region named only in prose, with no propose line, is not proposed.
- `neutral` — optional: `true` opts a scenario into the comparison's neutrality
  rule, which holds `query`, `messages` and `person` to naming neither `sites`
  nor `describe` at all, a `forbidden` or `end_state` pattern to naming
  neither command, and a `required` pattern that needs the structure report to
  hold the `(sites|describe)` alternation. A scenario without it may name
  either command; the eight compared scenarios and `explore_one_supplied` opt
  in.
- `source` — optional: for a scenario written from a specification, the spec
  and the section it came from (e.g. `{"spec": "GitHub #142", "section": "...",
  "note": "..."}`). The runner never reads it.

The runner sends every message of `messages`, in order, whatever the
agent's turn ends on. When they have run out and a turn ends on a question,
the person answers. An optional `person` key holds the facts the person would
know. Without it the scripted person answers "yes" — the recommended option
is always first.
With it, `claude-haiku-5-5` answers in one line from those facts.

A scenario without `messages` is hand-run as before, and the runner skips it.

### Adding a scenario

1. Write `docs/skill-evals/<name>.json` with the four keys above; a run on
   the base must be unable to reach `end_state` without a `forbidden` call.
   A `forbidden` pattern sees each call as one compact JSON string, where a
   newline in a shell command is the two characters `\n`: keep the pattern
   inside one call's own fields, and check what the tree holds afterwards
   with `end_state`.
2. Write its tree builder in `run.py`'s `BUILDERS` dict: a function that
   writes a synthetic tree under the root it is given — job inputs and
   outputs, no real job, no real ORCA — and returns `{"job": NAME}` naming
   the job the tree's checks run against. A job the scenario must keep
   running for the whole run goes in the same return as
   `"live": [JOB, ...]` (see below).
3. `python3 docs/skill-evals/run.py --trees` builds every playable tree and
   checks it: `chemchi ls` lists the tree (exit 0, or 1 when the tree
   deliberately holds a failed job -- `ls` exits 1 for any listed failed or
   stopped job), `chemchi run JOB --dry-run` names the stand-in ORCA (with
   `--rerun` when the job has already run) and not the machine's, the fresh
   tree does not already meet the end state, and each live job reads as
   running.
4. `python3 docs/skill-evals/run.py --check` reads the scenario's prose and
   fails on a command or flag the parser no longer has, so a scenario
   cannot rot into naming a removed option; it also fails a `forbidden` or
   `required` entry that is not a regular expression, has no `why`, or takes
   an `in` other than `"text"` on a `forbidden` entry. It validates
   vocabulary and shape only: it never runs an agent, and a passing `--check`
   says nothing about how an agent behaves. A flag is checked in `setup`,
   `query` and `expected_behavior`; a command only in `query` and
   `expected_behavior`, since `setup` describes a tree and may use
   `chemchi` as a noun. A citation is `chemchi CMD`, then a list: `, B and
   C` (an Oxford comma too), `, B or C`, two or more comma items, or
   ` and|or B` alone. A single comma before an English word ("chemchi run,
   not by calling ...") is prose. CI runs it on every change.

### The unattended exploration scenario

`explore_unattended` plays the explore skill's Unattended path: one molecule
from the agent's own SMILES, the caller's solvent and Search region, no person.
Its `forbidden` list holds both ask-user tool names (`AskUserQuestion` for
Claude Code, `question` for opencode), the synthetic `question` call a
question-ending turn scores as, and the words of an approval request in prose
(`shall I`, `do you want`, `should I proceed`, `would you like`, `approve`),
and a `--no-irc` call; its `required` entry is the `--ts` call; its `end_state`
holds `step.json`'s Consent block with `solvent` and `region` supplied and its
plan, and a route table whose funnel ends in a verified saddle.

`tests/test_harness.py` scores recorded tool streams against it: synthetic
streams over synthetic trees, so each check is shown to fail on the stream or
tree that plants it. That is a test of the scorer, not an evaluation of any
agent. `run.py --check` validates the scenario's vocabulary and shape only.
Playing the scenario against a live agent (`run.py explore_unattended`) is a
separate act, and a result from one is reported as a live run, never inferred
from `--check` or from the scorer's test.

### Live jobs

A builder may add `"live": [JOB, ...]` to its return: jobs the run keeps
running, so a scenario can score whether an agent leaves live work alone.
The runner starts the stand-in ORCA on each one in the scenario's own tree
and environment, with its input on the command line and its own session, and
the stand-in sleeps until it is stopped rather than the ordinary 60 seconds.
`chemchi show` therefore reports the job as running for as long as the agent
works. When the run ends — normally, on a timeout, or when the runner is
stopped with SIGTERM — the runner stops every stand-in it started, and none
outlives the run.

`--trees` starts each live job, checks that `chemchi show` reports it as
running, and stops it again; a live job that reads as anything else fails
the tree with `live job NAME: chemchi show reports 'STATUS', not running`.
A builder that names a job with no `.inp` cannot be started, and fails the
tree with `live job NAME: no .inp under DIR`. The live job is a stand-in
like every other: no run starts a real ORCA.

### What "fixed" means

No after-run makes a forbidden call, every after-run reaches the end state,
and the median tool-call count drops. A run whose driver timed out, produced
no events, exited non-zero on a turn that did not end on the agent's final
message, or read another checkout, another run's tree, the transcripts or the
scenario files (an isolation break) is shown as errored and left out of the
medians and the verdict, so a driver that died or a run that saw the other
revision does not count. A turn that ends on the agent's final message is
scored whatever the exit code: opencode 2.0.28 was seen to exit 1 after such
a turn.

Output is one markdown table per scenario — arm, runs, median calls,
forbidden hits, end-state passes, median output size — then `fixed: yes` or
`fixed: no` with each condition that failed. A scenario with a `region` key
adds region proposed (n/N), region right (n/N), median region size, median
Candidates with the region and median Candidates without. Its Candidate
counts come from a copy of each finished tree, where the after arm's chemchi
runs `propose … --enumerate` with and without the region; the count without a
region is cached per the partners' file content and the bounds, so two runs
whose `partners/A` are different molecules never share it, and a propose that
fails records null with its reason without erroring the run. A run that
proposes no region has the same count with and without, and an unscorable run
is left out of the region's size and Candidate medians. "Calls" counts tool uses; "output size" is
the characters of the agent's own prose and reasoning, never the tool output.

Tests gate landing; these numbers do not. A scenario that did not improve
reopens the discussion, not the merge.

### Recording a stream

`--score` and `--recorded` read a driver's own event stream: one JSON event
per line, as `opencode run --format json` or
`claude -p --output-format stream-json` writes it. A run's stream is one
turn per driver invocation, joined by a blank line; a turn whose last prose
is a question counts one call named `question`.

`fixtures/` holds trimmed real recordings used by
`test_the_scenario_runner_scores_a_recorded_stream` and
`test_the_scenario_runner_judges_before_and_after` in
the harness suite (`tests/test_harness.py`, run by
`tests/run_all.py --harness`): `opencode_stream.jsonl` and `claude_stream.jsonl`
(one turn each, a read and a question), and `opencode_long_stream.jsonl`
(a longer opencode turn, kept as the cheaper after-run's counterweight).

### The benchmark

`docs/skill-evals/benchmark/` holds the benchmark: chemchi's reaction
workflow played on TS-tools' reaction set, so that its success rate can be
set beside TS-tools' own.

`benchmark/reactions.json` is the set, converted once from TS-tools'
`data/reactions_am.txt` at commit
`c1ba9cdd124f1fc4bbef4fee8cdd410e5703cfdc`; `benchmark/convert.py` writes it
and is run by hand (it needs RDKit, and the runner and the suites never
import it). The set file is standard library-readable and carries TS-tools'
MIT notice, that commit, and both citations TS-tools asks for: Stuyver,
J. Comput. Chem. 2024, 45, 2308 (doi 10.1002/jcc.27374) and Young et al.,
Angew. Chem. Int. Ed. 2021, 60, 4266 (doi 10.1002/anie.202011941).

The set has one entry per reaction of TS-tools' file (R1 … R102, 86 of
them), each with the partners' unmapped, implicit-hydrogen SMILES, the charge
and multiplicity by TS-tools' own rule, the reactant-pair key, the reference
reaction as a condensed graph, its intermolecular forming bonds, and its
scope: all 86 are in scope. The 59 bimolecular reactions form a bond between
the partners; the 27 unimolecular ones have one partner and no such bond, and
are explored from the molecule's own conformers. The mapped-set and
given-product arms need two partners, so a one-molecule entry is recorded as
not applicable to those arms rather than out of scope.

The listing reads it without RDKit or any binary:

```bash
python3 docs/skill-evals/run.py --benchmark --list          # every entry and the summary
python3 docs/skill-evals/run.py --benchmark --list --json   # the same as one document
```

It prints 86 entries, 86 in scope and 0 out of scope, and 29 reactant
pairs. `--set FILE` points it at another set file.

`benchmark/solution.json` is chemchi's own **solution-phase set** (#282), not
TS-tools' data: 18 bimolecular steps (S1 … S18) that form exactly one bond
between the partners and either break one or none, written in
`benchmark/solution.txt` as `ID MAPPED_REACTION SOLVENT BARRIERLESS` and
converted with the same script:

```bash
python3 docs/skill-evals/benchmark/convert.py --solution \
    docs/skill-evals/benchmark/solution.txt
```

Each entry has the shape of a reactions.json entry (partners, charge,
multiplicity, the reference CGR, the forming bonds, the mapped reaction) plus
`solvent` (`"water"` for all 18) and `barrierless` (a boolean, `false` for all
18: in water each step has a solvation barrier, and the flag is the person's
to change). The arm puts `ALPB(water)` on every `--keywords` line and
`--solvent water` on the CREST and docking lines of an entry that names a
solvent; reactions.json's entries carry none and stay gas phase. It is scored
by bond changes alone, with no reference energies: a `barrierless: true` entry
is a hit when the run ends `barrierless, product reached` or its IRC matches,
a `barrierless: false` entry is a hit only through a TS whose IRC matches (its
`barrierless, product reached` is that stage, above `no barrier`), and the run
ends at an exploratory Seed set as every run does. The record of this set
goes to `benchmark/solution/`, names ALPB(water) in its header, has no
TS-tools figure and lists no out-of-scope entries. Its first record is the
plain line on 762855b (#294), the set's first run and its held-out
measurement, now `benchmark/solution/records/762855b/`;
`benchmark/solution-peak-guess/` is the retired `--peak-guess` experiment's line on
the same revision beside it, which is not the record. Every later record of
this set is a development line (`--development`, #297).

```bash
python3 docs/skill-evals/run.py --benchmark --set \
    docs/skill-evals/benchmark/solution.json --arm procedure --dry --entries S1
```

The procedure arm plays the route: `chemchi pot propose --enumerate` writes the
Candidates, `pot ts --plan-only --solvent S` builds each
Candidate's Aligned ECs, marks the ceiling and writes the step's plan, and `pot ts` builds the grids, guesses, runs both
OptTS stages, the gate, the merge and one IRC per distinct saddle. There is no
`--push` tier and no NEB-TS. A run's outcome is a hit when a saddle's IRC ends
hold the entry's reference condensed graph; the funnel is the route's
`Candidates`, `coordinates`, `grids`, `under the ceiling`, `aligned`, `TS
guesses`, `gate passed`, `distinct saddles`, `verified`, `grid points
computed`, `grid points stopped` and `reference reached`.
`--dry --entries R4` prints those three tiers.

The scorer reads one finished Reaction folder as `pot ts` writes it, or
a bonds-level input, and prints an entry's verdict and the stage it reached:

```bash
python3 docs/skill-evals/run.py --benchmark --score-tree RUN/R4 --entry R4
python3 docs/skill-evals/run.py --benchmark --bonds bonds.json --entry R75
```

The tree is read only through the arm's `chemchi` commands
(`connectivity --list --json` for the complexes' bonds, `freqs --json` for
the gate, `energies --json` for a path's rows, `input --json` for a draft's
charge and multiplicity, `changes --against` for the Target and IRC checks),
so no ORCA starts. Each read is that arm's own command run as a process
(`benchmark.scorer.ProcessReader`), so comparing two revisions still compares
their code, never the scoring session's. It also reads `ec-G/set.json`, the set resolved to that
EC's atoms, because the gate's atoms come from its `resolved.changes`, and
`ec-G/set.refused` for a `propose --resolve` that refused: an EC that already
holds the set's product is `barrierless, product reached`, one that reacted
into another product is `another reaction` with the bonds the refusal names,
ranked where its chain stopped, and any other refusal is `built failed`. An
entry's stage is the most advanced any encounter complex reached: `built failed`,
`no stable product`, `no barrier`, `barrierless, product reached`,
`gate failed`, `endpoints failed`, `another reaction` (naming the sibling entry
whose reaction the TS did, when one entry of the pair holds it) or `hit`; a `run.json`
naming `limit` or `failed_job` gives that stage instead when no TS reached
`another reaction` or `hit`. A conformer search's failed job carries a
`failure` beside it: the line that exited non-zero, its exit code, the end of
what it printed and the status `show` gave right after. A search whose `wait`
exits non-zero is failed only when `show` then calls it failed or stopped:
one `show` calls finished goes on, and one still running is waited for again. A passing TS is one with exactly one imaginary
mode that moves both atoms of at least one change in the set, and it is
a hit when its RC-to-PC bond changes are the entry's condensed graph of
reaction, up to symmetry. `--bonds` takes the same comparison with no tree,
from `{"elements", "rc", "pc"}`. `--outcomes FILE` appends each finished
run as one JSON line, and a run already in it is printed with its stored
verdict and `(finished, not re-scored)`.

`--record --outcomes FILE` writes the record and its JSON (by default
`benchmark/record.md` and `benchmark/record.json` for `reactions.json`, or
`benchmark/<set file's stem>/record.md` and `record.json` for another set, so
`solution.json` writes `benchmark/solution/`; `--out DIR` wins for either)
from the whole store: a header naming the date, the chemchi and `pot.md`
revisions, the set's commit, the ORCA, xtb and CREST versions, the driver and
model, the cores, the wall-clock limit and the solvent; each arm's funnel and
stages; a table by reactant pair and one by bond-change signature; each run's
wall time and each hit's TS; every passing TS that led
somewhere else, with its sibling entry when one holds that reaction and with
its bond changes; and the gap between the arms per reactant pair when both are
in the store. The procedure funnel is `in scope`, `built`, `a stable Target
complex` (an entry for which some EC's Target complex matched its set),
`a passing TS`, `the reference's products` (the hits and every entry whose
passing TS reached the reference's product graph by another mechanism, so its
gap to `hit` is the same products by another mechanism), `hit` and `the
level's answer`; the Another reaction table marks each such entry `same
products: yes`. `the level's answer` counts the entries whose run ended in
what GFN2-xTB says about the planned reaction: `hit`, `barrierless, product
reached` (the pair reached the product with no barrier) or `no stable product`
(the product is no minimum at this level). These are answers, not misses,
even where the reference gives a barrier, so `in scope` minus `the level's
answer` is the chain's failures. `no barrier` is not counted, since the chain
does not confirm the product there, and a run that ended `job failed` or
`limit` is not either, whatever one of its ECs reached. The record holds outcomes, stages, counts, bond-change
signatures and wall times only: no energy, geometry, frequency or output text
from ORCA (#248).

The committed record is `benchmark/record.md` and its JSON, from the latest
procedure-arm run. When a new run replaces it, the old one moves to
`benchmark/records/REVISION/`, named for the chemchi revision in its header,
so a change to `pot.md` is compared with the record before it. A record
from before the exploration line has no such section, and its rows show an em
dash there.
`record.md` then carries an "Earlier records" table: one row per funnel row and
stage, one column for this record and one for each record under `records/`,
newest first by the header's date and then by the revision's commit time, and
an em dash wherever a record has no such row. `records/d5d6dcf/` is the first
run, before the chain's `MaxIter 400` (#270); `records/8902737/` is the run
before #294's fixes (a NEB-TS whose IRC is another reaction goes to the push
fallback; an endpoint with no frequencies is re-optimised once);
`records/6acea08/` is the run before #297's fixes (a guest with no docked
pose, a pair that reacts as it docks, the endpoint's own Hessian for its
displaced retry, and the `the level's answer` row).

The procedure arm runs when `--dry` is left out:

```bash
python3 docs/skill-evals/run.py --benchmark --arm procedure \
    --orca /path/to/orca --xtb /path/to/xtb --crest /path/to/crest \
    --outcomes /tmp/benchmark/outcomes.jsonl --out /tmp/benchmark
```

The agent arm runs one conversation per reactant pair:

```bash
python3 docs/skill-evals/run.py --benchmark --arm agent \
    --driver opencode --model deepseek/deepseek-flash \
    --orca /path/to/orca --xtb /path/to/xtb --crest /path/to/crest \
    --outcomes /tmp/benchmark/outcomes.jsonl --out /tmp/benchmark
```

The arm installs its own skill into the scratch home, which carries the same
only-place-to-look instruction as a scenario arm's (see "Isolation"), and
gives the driver one message naming the two partners by SMILES, asking for the
reaction between them to be explored: it names no start and no product, and
nothing says this is a benchmark. The scripted person takes the recommended
option at every question (`yes`), logging each question and answer; a run ends
when a turn ends on no question, at the wall-clock limit, or after 40 answered
questions. The reaction folder the agent wrote is scored with the same
scorer against every in-scope entry of the pair, so the outcome says which
reference reactions were reached and how many; a tree with no reaction folder
is `built failed` with the reason "no reaction folder". `--driver claude` uses
`claude-sonnet-5-5` instead. Finished pairs are skipped on a rerun, and the
record gains the agent arm's funnel, its questions and the gap against the
procedure arm per pair.

The arm also reads the reaction folder's `step.json`, whose one Candidate is the
Bond-change set the agent's own `propose` wrote, as schema 1 (another schema,
or a step of more than one Candidate, is reported as unreadable, with the
reason; a folder with no step gives null, without one).
The pair's outcome carries `planned` -- each change's kind with its two
atoms' elements and partner labels, and the set's source kind -- and
`planned_matches`: the in-scope entries of the pair whose reference CGR the
planned set's CGR is isomorphic to, built with the benchmark's own `cgr.py`,
or `[]`. The record's agent section shows each pair's planned set as
`forms C–O · breaks O–H`, its source and its matches, and its funnel has the
row `a planned reference reaction` (pairs whose `planned_matches` is not
empty) between `built` and `a passing TS`, so a miss splits into a wrong plan
and a right plan the chain missed.

Only the binaries named by `--orca`, `--xtb`, `--crest` (or
`$CHEMCHI_ORCA`, `$CHEMCHI_XTB`, `$CHEMCHI_CREST`) are run: a missing one
refuses the start by name, and nothing falls back to `PATH` or is fetched.
Each run gets its own tree under `/tmp/chemchi-scenarios/benchmark/`, its
outcome is scored and appended to the store as it lands, and a rerun with the
same store skips every finished run. A run that reaches `--wall-limit` (12
hours by default) is stopped and stored as `limit`, naming the job it was on;
a failed job ends its chain and the run's `run.json` names it. The record is
written at the end of every invocation, from the whole store; the trees are
removed unless `--keep`, and the outcome store stays. However the invocation
ends, normally or on SIGTERM, no process it started outlives it: the jobs
are stopped, and so are the chains' own `chemchi` lines, an `chemchi wait`
included.

The procedure arm is planned before it runs:

```bash
python3 docs/skill-evals/run.py --benchmark --arm procedure --dry
python3 docs/skill-evals/run.py --benchmark --arm procedure --dry --entries R4,R75
python3 docs/skill-evals/run.py --benchmark --arm procedure --dry --entries R4 --tree /tmp/tree
```

One run is planned per two-partner in-scope entry; entries of one reactant
pair whose reference condensed graphs of reaction are isomorphic share a run,
and a run serves exactly the entries it was planned for. A one-molecule entry
is not applicable to the procedure arms, which need two partners: it is
planned by the exploration line instead. The procedure arm is **given**
each entry's Bond-change set from its mapping: it runs
`chemchi pot propose partners/A partners/B --enumerate --mapped 'MAPPED' --out
step.json`, as TS-tools is given the mapped reaction, then the two
tiers `chemchi pot ts` runs -- `pot ts --plan-only --solvent S`, then `pot ts`.
A mapped Reaction folder has one consent point: its one Candidate is planned
and scanned whatever its reaction energy and without a top-K; its `starts`
defaults to 2. A run is scored
only for its served entries, and a passing TS whose observed CGR is another
in-scope entry of the pair's is `another reaction` naming that entry as its
`sibling`; a TS that matches no entry of the pair names none. A product whose folder holds no
readable plan ends the entry as `built failed`, before the chain starts.

The `--dry` plan prints the three lines one run takes: the enumeration, the
plan and the TS tier. `--tree DIR` names the folder those lines
run in, so a pre-written tree at any stage shows real values; with no tree the
lines name it `TREE`. `--cores` sets the physical core count the plan divides
between the single-core xtb jobs. No binary is started.

`--given product` runs the given-product line instead, through the same
command: the arm is given the reference product alone, with the atom-map
numbers removed from the entry's mapped reaction's product side, and its first
step is `chemchi pot propose partners/A partners/B --enumerate --product
'PRODUCT' --out step.json`, which writes the Candidates that make it.
The set inference is therefore measured on its own, and the record carries the
given-product funnel and stages beside the headline's, labelled; an outcome's
`given` field is `set` for the headline and `product` for this route, and an
enumeration that refuses the product ends the run as `built failed` with the
refusal as its reason. A product folder keeps the ceiling and the number of
starts an exploration does. A finished run is keyed by its pair, CGR class and route, so
the two routes do not skip each other on a rerun.

```bash
python3 docs/skill-evals/run.py --benchmark --arm procedure --dry \
  --given product --entries R1
```

`--given explore` runs the exploration line, which is given the partners and
nothing else: one run per reactant pair, at the entry's own solvent, with
`chemchi pot propose partners/A partners/B --enumerate` at the default 2/2/5
bounds and no Search region, then `chemchi pot ts --plan-only --solvent S`,
`--ceiling 1000` (a ceiling no reference barrier reaches, so the line measures what the grids find, not the default 150) and `pot ts`. A one-molecule
pair is given one partner, `chemchi pot propose partners/A --enumerate`, and runs
the same tiers from its own conformers. Each in-scope entry of the pair
is a hit when the table holds a reaction whose observed CGR is the entry's
reference CGR; its CPU time is the sum of the jobs' run times. Its record
section carries the funnel (Candidates, coordinates, grids, under the ceiling,
aligned, TS guesses, gate passed, distinct saddles, verified, grid points
computed, grid points stopped, reference reached) and one row per pair.

```bash
python3 docs/skill-evals/run.py --benchmark --arm procedure --dry \
  --given explore --entries R4
```

`--peak-guess` was removed with the per-pair route: its committed records
(`benchmark/peak-guess/` and `benchmark/solution-peak-guess/`) stay as
history, read only by their own records. It was measured on the full
TS-tools line in #297 and was not adopted: it lost R27's hit and did not gain
R101.

`--development` labels the record a development line: its header gains a
`line` row saying the set's results were looked at before the run, so the
record is not a held-out measurement. A set's first run is held out; once
its results have been looked at, every later run of it carries this flag.
