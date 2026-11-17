# Jobs on another machine

Part of the chemchi manual; the front door is [README.md](../README.md).

## Jobs on another machine

**Which setup.** chemchi can watch jobs in three arrangements; the first is
the default, and the only one where the agent keeps working while the laptop
is closed:

- **chemchi and the agent on the machine that holds the jobs, the person
  attached over ssh.** A cluster login node, a homelab box or a workstation
  that is always on; nothing changes for people who work this way.
- **chemchi on another always-on machine, the jobs on a shared cluster.**
  `chemchi --root HOST:PATH` there, so the cluster installs and runs nothing
  extra.
- **chemchi and the agent on the laptop.** The same `HOST:PATH`; the agent
  works while the person does, and the jobs never depend on the laptop.

The rest of this section is the second and third arrangement: every read
command takes `--root HOST:PATH`, and `chemchi tui HOST:PATH` draws the TUI
on a directory of another machine.

**The TUI on another machine.** `chemchi tui HOST:PATH` (or `chemchi
HOST:PATH`) opens the ssh connection in the foreground first, so a password
or a second factor is typed in the terminal before the screen opens. Jobs
appear as the first sync arrives, and the TUI re-syncs every 15 seconds and
on `r`; the jobs pane's bottom border says when it last synced, or why it could not.

**The mirror.** chemchi keeps a local copy under
`$XDG_CACHE_HOME/chemchi/remote/<host>/<name>-<sha8>/` of only the files it
reads: each job's `.inp` (ORCA's own generated inputs excepted), its `.out`
where one exists, and its `.xyz` files up to 64 MiB; hidden directories are
not entered. The whole remote root is mirrored whatever `--exclude` says, so
two callers with different filters cannot delete each other's files. Each
sync sends a small standard-library Python script over the person's own ssh;
it lists the tree, returns the bytes appended since the last sync, asks the
machine's `squeue` and process table what is running, and exits. The
unchanged parser, TUI and commands then run on the mirror. Only a `.out`
grows: it is sent from its mirrored length onwards, while a re-run or any
other changed file is sent whole. Bytes travel zlib-compressed, at most
64 MiB of file bytes per ssh call. A 21 GB tree of ORCA output mirrors as
under 1 GB, and the first sync takes seconds to minutes; while it moves more
than 16 MB chemchi prints `chemchi: mirroring HOST:PATH: done of total MB`
to stderr. Later syncs send only what changed, so a quiet tree costs one
small listing. Nothing is installed there and nothing stays running: one
short script per sync.

**Freshness.** A one-shot command syncs first unless the mirror synced
completely less than ten seconds ago; `wait` syncs on every poll, and the TUI
every 15 seconds and on `r`. Two syncs of one mirror never overlap. Mirror
mtimes are the remote's own, moved by the measured clock offset, so
`--liveness mtime` reads the same ages as on the remote machine; `auto` uses
the remote's `squeue` where it has one and its process table otherwise.

**Read-only for now.** `chemchi edit`, `chemchi derive`, `chemchi check`,
`chemchi run`, `chemchi stop`, `chemchi clean`, `chemchi files`, `chemchi new`
and `chemchi build` exit 2 on a remote root: changing or judging a job needs
the machine that holds it, and that comes in later plans. The mirror holds
only inputs, outputs and `.xyz` files.

**The connection.** ssh is the person's own (`CHEMCHI_SSH` overrides the
program), and one connection is shared for 30 minutes after its last use.
`chemchi connect HOST` opens it in the foreground, where a password or a
second factor can be typed; `chemchi connect HOST --check` only says whether
it is already open. A command that finds no connection fails at once with the
`chemchi connect HOST` line to run, instead of waiting at a prompt.
`CHEMCHI_REMOTE_PYTHON` names the interpreter on the remote machine (default
`python3`; it must be Python 3.6 or newer, standard library only). The paths
`chemchi view` prints for a remote TUI are mirror paths, and every command
accepts them.
