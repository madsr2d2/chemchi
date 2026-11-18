# The chain reads in-process, and steps that start or stop a job stay processes
Supersedes ADR 0021.

`core.chain.Reader` answers each of the chain's reads by calling that
command's core function with a typed request: `core.reads.read_show`,
`read_input`, `read_geom`, `read_freqs`, `read_energies` and `read_reactivity`. (Amended 2026-11-18: `sites` is replaced by `describe`, and its chain read is `read_reactivity`; ADR 0063.)
The request carries what the work may look at. The jobs are loaded under the
tree by `core.jobload`, which the command tier uses too. The tree and the
environment an env-file `XTBEXE` is resolved in are fields of the request, not
the process's working folder or environment. A read that finds no job answers
None, as a command that exited 2 did, and its document is the one `--json`
prints, lists for tuples and string keys.

ADR 0021 put a forking helper (`core.readhelper`) between the chain and the
CLI. The helper existed to avoid the command tier's import cost: a fresh
process for a read cost 122 ms, almost all of it importing the CLI, a fork from
an imported parent cost 25 ms, and calling the handler in-process cost 13 ms
(ADR 0021's measurements). An in-process call does not import the command
tier at all, so the cost the fork avoided is not paid, and the helper, its
request protocol, its fallback to a real process and the
`CHEMCHI_READ_HELPER_PID` marker its tests used are removed.

ADR 0021 rejected calling the handler in-process for two reasons: the chain's
worker threads share a `Reader`, so a working-folder change in one is not safe
for the others, and state would carry from one read to the next. Neither holds
for a core function that takes its folder and environment as fields. The
`Reader` calls no `os.chdir` and hands the read functions its own environment;
it joins its tree with the working folder once at construction (`link/..`
still names the folder the link points past), so a later change of the folder
moves nothing. What it does take from the process is what every command takes:
the state cache's folder and the liveness probe's `PATH` and test file, read
by `core.jobload` and `core.liveness`. State that carries between reads is the
state cache every command already shares, which `--no-cache` refuses.

The core does not import the command tier. The read functions live in
`core.reads` for that reason, and the handlers of `show`, `input`, `geom`,
`freqs`, `energies`, `sites` and the others only read their flags into the
request and render the answer.

A step is a typed value. `chain.Run`, `Wait`, `Stop`, `Dock`, `DeriveCrest` and
`Pick` render to the `chemchi ...` line the plan prints, and `chain.execute`
runs the same words as a process: `[sys.executable, "-P", "-m", "chemchi",
...]`, the interpreter that runs the exploration, with this checkout's source
on `PYTHONPATH` (`explore_route.step_environment`). `-P` keeps the tree the
step runs in off `sys.path`, as the launcher script's directory did. The
temporary launcher script the exploration wrote is removed. A benchmark arm is
a separate installed tree, so its `Arm` still names its own `bin` and a step
runs that arm's `chemchi`; the benchmark scorer reads an arm through the arm's
command line (`benchmark.scorer.ProcessReader`), so an arm is scored by its own
code and never by the code of the session that scores it.

Steps that start, wait on or stop a job stay real processes, and so do the
steps that write but do not start one (`derive`, `dock`, `propose --pick`). A
stopped job must see the signal it always did, a `wait` has a job to follow
rather than a tree to read, and keeping the writers as processes keeps every
file they write identical to before. A test starts the stand-in ORCA through
the chain, stops it through the chain, and asserts that an `chemchi stop`
process ended the stand-in's own pid.

Rejected:

- **Keeping the helper for the benchmark arms.** An arm is read by its own
  code through its own command line; a helper would be a second way to do that.
- **Reading through the process's environment.** The chain's threads share a
  reader; the environment is the request's field.
- **Making `stop` an in-process call.** A stop that ends a process tree on the
  person's machine is the one step whose signal a real process must carry.
