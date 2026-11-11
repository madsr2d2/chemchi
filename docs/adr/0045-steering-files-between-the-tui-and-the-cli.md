# The TUI and the CLI agree through state files

The person's TUI and the agent's CLI sit over the same machine -- under tmux, herdr, screen or plain ssh, in one session or in two -- and are wired together by files and nothing else: no daemon, no socket, no multiplexer coupling, so the arrangement does not depend on which terminal holds which side. The file names, the liveness rule and the atomic write are below (D3, D4).

D3: the state lives under `$XDG_STATE_HOME/orcamon`, or
`~/.local/state/orcamon` when `XDG_STATE_HOME` is unset or empty.
`view-<host>-<pid>.json` is written only by the TUI with that pid and says
what it shows; `focus-<host>-<pid>.json` is written only by the CLI and read
(renamed, then deleted) by that TUI; `scan-<host>-<pid>.json` is written only
by that TUI and says what its last scan pass cost. Every write is atomic -- a
temporary file in the same directory, then `os.replace` -- so a reader never
sees half a document.

D4: a TUI is live when its view file is on THIS host -- `<host>` is
`socket.gethostname()` with every character outside `A-Za-z0-9._-` replaced
by `_` -- and its pid still exists (`os.kill(pid, 0)` does not raise
`ProcessLookupError`; a `PermissionError` counts as live). The CLI talks to
the live TUI with the largest `updated_unix_s`, the one changed most
recently; another host's files are never read. A TUI removes its own two
files when it exits and, when it starts, the files of dead pids on this
host.
