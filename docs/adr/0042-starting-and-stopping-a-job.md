# Starting and stopping a job has one way

The two places a mistake costs the most are starting a job and stopping one, so both live in one module, each with one way to do it (D4-D7 below); a wrong binary or a login node is refused before anything runs.

D4 -- start. `start_orca` runs `[<absolute ORCA path>, "<stem>.inp"]` in the
job's directory, with stdout and stderr into a NEW `<stem>.out` (mode "x", so
an output that already exists is never overwritten), stdin from /dev/null and
`start_new_session=True` so the agent's shell exiting or timing out does not
take the job down. It watches for `settle` seconds: an ORCA that exits in that
time is reported with its status and the output's last lines. `start_program`
starts an xtb or CREST job the same way, from the job file's own command,
without a shell, with the threads the command names in `OMP_NUM_THREADS`,
`OMP_STACKSIZE=4G` when the parent sets none, and the child's stack soft limit
raised to its hard limit, which xtb asks for on large molecules.

D5 -- which binary. `--orca PATH`, else `$ORCAMON_ORCA`, else `orca` on PATH,
resolved with `os.path.realpath`. It must be an executable file whose
directory holds at least `MIN_ORCA_MODULES` entries named `orca_*` -- the real
ORCA's own modules, which no other program called `orca` (the GNOME screen
reader is one) has. xtb and CREST take `--xtb`/`--crest`, else `$ORCAMON_XTB`
/ `$ORCAMON_CREST`, else `xtb`/`crest` on PATH, and must say their own name in
`--version`: they ship no module directory to recognize them by. The caller may
pass the per-root `.orcamon.env` merged under the process environment, so a
machine that keeps the binary off the PATH can name it once in that file
(ADR-0009); the process environment still wins on a clash.

D6 -- where. A SLURM login node is a machine where `squeue` and `sinfo` are
on PATH and `sinfo -h -N -o %N` lists nodes that do not include this machine's
hostname or its short name. A job started there would run on the login node,
so `run` refuses unless `--local`; where `sinfo` cannot answer, nothing is
refused.

D7 -- stop. `stop_tree` signals only the job's own processes: every process
named `orca` (its `/proc/<pid>/comm`) whose working directory is the job's and
whose command line names `<stem>.inp`, plus all their descendants. An xtb or
CREST process has no driver, so its own name and the coordinate file its
command line holds decide (`program_pids`). SIGTERM to all of them, then
SIGKILL to any still alive after `grace` seconds. A zombie counts as gone, and
`os.waitpid` reaps one where it is ours to reap.

Linux `/proc`, read with plain file reads and no psutil (amended 2026-11-16, below).

## Amended 2026-11-16: RDKit is a dependency

This file said the `/proc` reads are "standard library only: this is what an
agents-only server has". The reads stay plain file reads, but the reason is
no longer that the package has no third-party tier: RDKit is a declared
dependency (ADR 0058), and the core may import it. Only `core/remote_helper.py`
is standalone standard library.
