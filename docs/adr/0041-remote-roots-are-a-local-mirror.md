# Remote roots are a local mirror, not a remote parser

The person's machine keeps a local mirror of the files chemchi reads on another machine, and runs the unchanged parser, TUI and commands on it. Parsing on the remote and sending JSON would not do: the TUI draws plots, geometry, modes and paths from the full parsed job, which no JSON document carries.

**What is mirrored.** In every directory under the remote root (hidden
directories are not entered) that holds at least one `<stem>.inp` which is
not ORCA's own generated input, each such `.inp`, its `.out` when it exists,
and every `.xyz` of at most 64 MiB. Always the WHOLE root: `--exclude`
filters the mirror locally, never what is mirrored, so two callers with
different `--exclude` cannot delete each other's files.

**What is sent.** A `.out` is sent from the mirrored length onwards while its inode is
unchanged and it has not shrunk, and from 0 otherwise; any other file is sent
whole when its (inode, size, mtime_ns) changed. Bytes travel zlib-compressed
at level 1, and one ssh call sends at most `SYNC_CALL_BYTES` of file bytes;
the client repeats calls until the mirror is complete.

**ssh.** It is the person's own `ssh` (`$CHEMCHI_SSH` overrides the program) with
a shared control connection that outlives a call for `CONTROL_PERSIST`. A
call no person is watching adds BatchMode and a connect timeout, so it fails
instead of waiting at a prompt; `chemchi connect HOST` opens that connection
in the foreground, where a password or a second factor can be typed.

**Where a mirror lives.** A mirror lives at `mirror_root(spec)` with a `.chemchi-remote.json`
marker at its root. A path inside a mirror is a handle: any command given one
works on that mirror as on `--root HOST:PATH`, so the paths `chemchi view`
prints for a remote TUI work in every command.

**Freshness.** A one-shot command syncs first unless the mirror was synced
completely less than `FRESH_S` ago; `wait` syncs on every poll and the TUI
every 15 s (`REMOTE_SYNC_S`). Syncs of one mirror never overlap: each holds
an exclusive `fcntl.flock` on `<mirror>/LOCK` for the whole sync.
