# Workflows

Part of the chemchi manual; the front door is [README.md](../README.md).

Each workflow below points at the skill file that describes it in detail; read one with `chemchi skill --file NAME`.

## Saving a structure

`chemchi snapshot JOB` renders a job's latest geometry as text — the same
renderer the TUI's geometry pane draws with — and `chemchi freqs` names the
atoms a normal mode moves most.

Reading a structure, drawing a mode and saving the result are described in
`monitoring.md`; read it with `chemchi skill --file monitoring.md`. The flags
are in [the command reference](commands.md) and `chemchi snapshot --help`.

## Reaction paths

An IRC, an NEB path and an ORCA-DOCKER pose set are paths: one row per point
with `chemchi energies`, one geometry with `chemchi geom`, and the TUI's
chart scrubs along them.

Making one is in `barrier.md`, `pot.md` and `ts-multilevel.md`; reading
one is in `monitoring.md`. Read them with `chemchi skill --file NAME`.

## xtb and CREST

A standalone xtb or CREST run beside an ORCA job is a job too; chemchi finds
it however it was launched and reads its status and files.

The discovery, status and result rules are in `crest.md`; read it with
`chemchi skill --file crest.md`.

## A new job from an existing one

`chemchi derive SRC` makes a new job from an existing one's geometry, and
`chemchi new` makes one from a structure file or a SMILES.

Both workflows, replacing the seed in place and the checks they run are in
`new-jobs.md`; read it with `chemchi skill --file new-jobs.md`. The flags are
in [the command reference](commands.md) and `chemchi derive --help` / `chemchi new --help`.

## Docking two jobs

`chemchi dock` writes a docking job from a host and a guest, having them
docked with xtb or with ORCA-DOCKER.

Its flags and point defaults, the folders it writes and the xtb build it
needs are in `docking.md`; read it with `chemchi skill --file docking.md`.

## Changing a geometry

`chemchi edit` changes one bond, angle, distance or group in a copy of a job's
geometry, and `chemchi displace` pushes a geometry along one of its normal
modes.

The workflow and the refusals are in `editing.md`;
read it with `chemchi skill --file editing.md`. The flags are in
[the command reference](commands.md) and `chemchi edit --help`.

## Selecting groups of atoms

The TUI's geometry pane holds the picks and a larger group; `chemchi select`
builds the same group on the command line, and both carry it to `chemchi
focus` and `chemchi derive`.

Choosing the group, moving it as one body, putting it in the QM region and
reading its cut bonds are in `editing.md`; read it with
`chemchi skill --file editing.md`.

## Building a molecule

`chemchi new` makes a job from a structure file or a SMILES, and `chemchi
build` replaces picked atoms with a fragment.

The SMILES caveats and the build workflow are in `building.md`; read it with
`chemchi skill --file building.md`. The flags are in [the command reference](commands.md)
and `chemchi build --help`.

## Running and stopping

`chemchi run JOB` starts the job on this machine and detaches it; it checks
the input first and refuses a job that is already running, has errors, needs
`mpirun` that is missing, or already has an output (`--rerun` keeps it).

```
chemchi run opt
chemchi wait opt --until done
chemchi stop opt
chemchi clean opt --scratch --dry-run
chemchi clean opt --scratch --yes
chemchi files opt
```

`wait` blocks and exits 4 on timeout, saying where each job stands; run it in
the background with a timeout past the job's own, or use `--report` for one
poll. `stop` ends only that job's process tree. `clean` removes only scratch
after a `--dry-run` and a `--yes`. `files` counts a directory's files by kind.
When running `chemchi pot ts --cores N` on a hybrid CPU, keep `N` within the
fast physical core count (or its SMT threads) so jobs stay off slower E-cores.

The detail — the environment file, `stop`'s grace period, what `clean` keeps,
and a job SLURM runs — is in `new-jobs.md`; waiting and reading a running job
is in `monitoring.md`. Read them with `chemchi skill --file NAME`.

## Running CREST

`chemchi derive --crest` writes a CREST job, `chemchi run` starts it and
`chemchi stop` ends it.

Writing, holding, running and reading a CREST job are in `crest.md`; read it
with `chemchi skill --file crest.md`. The flags are in [the command reference](commands.md).

## State cache

Parsed state is kept in `$XDG_CACHE_HOME/chemchi/` (default
`~/.cache/chemchi/`), so a finished job's output is read once. An entry is
the parsed record as JSON under a `CACHE_VERSION`; it is read only at that
version and only when the output is the same file (inode) and at least as long,
and an entry of another version is read as no entry. `--no-cache` bypasses it. The TUI writes the cache
after its first full scan, every 60 s, at exit, and on SIGHUP/SIGTERM (a
terminal or multiplexer pane can go away without a clean exit).
