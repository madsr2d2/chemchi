# chemchi

chemchi — computational chemistry from the terminal.

Say *kem-chee*, like kimchi: the name is chemistry plus kimchi.

chemchi runs, watches and explores [ORCA](https://www.faccts.de/orca/), xtb and
CREST jobs. There are two tiers, both built on one parser and one report model:

- **`chemchi tui`, for people**: every job under a directory, live, over ssh,
  with the job list, convergence charts, the geometry, and a notification when
  something needs you.
- **`chemchi <command>`, for agents** (and scripts, and people in a shell):
  short, bounded answers about a job, with `--json` on every command and
  meaningful exit codes. An agent no longer greps an 85 MB `.out` file.

A person and an agent always see the same numbers: the TUI's summary pane and
`chemchi show` are two renderings of one report. chemchi reads the live log, so
its numbers are for monitoring and triage; for numbers you will quote, read the
finished job through ORCA's own structured output.

## Install

From a clone of this repository, with Python 3.11 or later:

```
uv tool install '.[tui]'    # or: pipx install '.[tui]'
```

| extra | brings | for |
|---|---|---|
| (none) | rdkit | every `chemchi <command>` |
| `tui` | textual, textual-plotext, plotext | `chemchi tui` |
| `procs` | psutil | liveness on a platform without `/proc` |

RDKit is a dependency, not an extra: it sits beside the ORCA, xtb and CREST you
install on the machine that runs the jobs. The development install is in
[CONTRIBUTING.md](CONTRIBUTING.md).

## For a person: the TUI

```
chemchi tui runs/           # every job under runs/, live
chemchi tui cluster:runs/   # the same on another machine, over ssh
```

[docs/tui.md](docs/tui.md) covers liveness, the TUI over ssh and working beside
an agent; [docs/remote-jobs.md](docs/remote-jobs.md) covers jobs on a cluster.

## For an agent: `chemchi show --json`

```
chemchi show opt/ts --json     # exit 0: the job is not failed or stopped; 1: it is
chemchi skill install --project .
```

`--json` prints one document, and the exit code says whether the job is failed
or stopped. `skill install` writes the shipped skill, which teaches an agent
every command; [docs/agents-guide.md](docs/agents-guide.md) describes it and
[docs/json-contract.md](docs/json-contract.md) holds the JSON contract, the exit
codes and the status and attention flags.

## ORCA, xtb and CREST are not included

chemchi ships no part of ORCA, xtb or CREST and never downloads them: it runs the binary you installed, under your own licence.
ORCA is free for academic and private use only; [docs/licence-and-scope.md](docs/licence-and-scope.md) has the full position.

## How this differs from YARP and Chemoton

YARP and Chemoton explore reaction networks: from reactants they enumerate and
evaluate many elementary steps, Chemoton with a database and calculators of its
own. chemchi separates the inner step from the outer strategy: `explore` runs
one deterministic, inspectable single-step search (one molecule or two partners,
deduplicated by Driver set) on the ORCA, xtb and CREST you installed, while the
person and their agent frame the flask, steer multi-step branching across
intermediates (avoiding blind $N^k$ network blow-up), and refine the competing
saddles to DFT. Reach for a network explorer when you want exhaustive network
growth; reach for chemchi to steer, inspect and converge a mechanism step by
step.

## The manual

| page | what it holds |
|---|---|
| [docs/commands.md](docs/commands.md) | every command's `--help`, one block each |
| [docs/json-contract.md](docs/json-contract.md) | the JSON documents, exit codes, status and attention flags |
| [docs/tui.md](docs/tui.md) | liveness, the TUI over ssh, working beside an agent |
| [docs/remote-jobs.md](docs/remote-jobs.md) | jobs on another machine |
| [docs/workflows.md](docs/workflows.md) | saving a structure, reaction paths, xtb and CREST, new jobs, docking, geometry, groups, building, running, the state cache |
| [docs/agents-guide.md](docs/agents-guide.md) | the shipped skill and how it stays current |
| [docs/licence-and-scope.md](docs/licence-and-scope.md) | what is not included, and the ORCA licence reading |
| [CONTRIBUTING.md](CONTRIBUTING.md) | tests, gates, labels and issue rules |

Design decisions are recorded in [docs/adr/](docs/adr/).
