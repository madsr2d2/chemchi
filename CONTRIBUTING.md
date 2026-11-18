# Contributing

chemchi is a general ORCA, xtb and CREST tool, not a reader for one project's
jobs. Its tests build synthetic job trees and use stand-in programs: they never
read a real job and never start ORCA, xtb or CREST.

## Development

```
python3 -m venv .venv
.venv/bin/pip install -e '.[tui,procs,dev]'
```

### Tests and gates

```
HERDR_ENV=0 .venv/bin/python tests/run_all.py --harness   # every suite: last line "0 failure(s)"
python3 docs/skill-evals/run.py --check                   # every command a scenario names is in the parser
.venv/bin/ruff check .                                    # lint and the function-size ratchet
.venv/bin/mypy                                            # the type checker over core and cli
.venv/bin/python tools/annotations.py                     # every public parameter is annotated
.venv/bin/python tools/reachability.py                    # no definition nothing reaches
.venv/bin/python tools/issue_references.py                # comments cite no issue or plan code
```

CI runs the same gates on Python 3.11 and 3.15. `tests/run_all.py` runs each
`tests/test_*.py` as its own process and ends with one `N failure(s)` line. Name
patterns, `--fast`, `--jobs N` and `--shuffle SEED` pass through to each file;
`--fast` skips a file's slow tests and `--harness` adds the skill-eval suite,
which you run after changing `docs/skill-evals/` or what a command accepts or
prints. A test file lists its tests at the bottom: a test not in the list never
runs. No test depends on the order the tests run.

Each file runs its tests over worker processes, by default the smaller of 8 and
the CPU count; `--jobs N` or `CHEMCHI_TEST_JOBS=N` sets it. A full run fails a
test that itself starts 100 or more processes unless it is on the file's slow
list. `CHEMCHI_TEST_TIMES=PATH` writes every test's time to that file as JSON.
CI validates its extras value against `pyproject.toml` with
`tools/check_extras.py` before pip installs it. `python -m chemchi.validate ROOT`
runs the parser over a real tree, for a person to read against the outputs.

## Changing the code

- The project's rules for contributors and agents are in [CLAUDE.md](CLAUDE.md);
  the agent workflow's pages (the tracker, the labels, the domain docs) are in
  [docs/agents/](docs/agents/).
- A command is one module in `src/chemchi/cli/commands/`, registered in
  `COMMANDS`, with an entry in `tests/compare_trees.py`, named in the skill's
  prose and pasted into [docs/commands.md](docs/commands.md).
- `docs/commands.md` holds every `--help` block, pasted at `COLUMNS=90` under
  Python 3.11 or 3.12: from 3.13 argparse renders them differently.
- Adding a key to a JSON document bumps its schema, as
  [docs/json-contract.md](docs/json-contract.md) records.
- No part of ORCA, xtb or CREST ships, and no real ORCA output enters the
  repository: no fixture, example or skill file comes from a real job
  ([docs/licence-and-scope.md](docs/licence-and-scope.md) says why).
- A comment or docstring gives the present reason and cites no issue or plan
  code; `tools/issue_references.py` fails on each.
- After changing a command or flag, reinstall the skill where it is installed
  (`chemchi skill --check --project DIR` says whether it is stale).

## Issues and labels

Issues and plans are written through an agent loop: a grilling turns an idea
into a spec, the spec into tickets, and an agent implements them.

| label | meaning |
|---|---|
| `needs-triage` | the maintainer has to evaluate it |
| `needs-info` | waiting on the reporter for more information |
| `ready-for-agent` | fully specified, ready for an agent to implement unattended |
| `ready-for-human` | needs a person to implement it |
| `wayfinder:*` | map and ticket kinds of the planning loop (`map`, `grilling`, `prototype`, `task`, `research`) |

The tracker is public, so an issue body carries no thesis numbers, no
unpublished systems, no absolute home paths and no host names.
