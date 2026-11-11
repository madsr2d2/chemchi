# The TUI paints rows while its first scan runs, off the main thread

The TUI's first scan reads every job's output end to end -- 667 MB and about
5 s on the measured tree -- and parses off the main thread, pushing what it
has every `PROGRESS_APPLY_S` (0.25 s) while the scan runs. Later passes are
cheap because little has usually been appended, but a job writing hard or a
tree with big outputs would still stall the UI if the parse ran on the main
thread, so every pass runs in a worker and the selected job is read first.

The scan thread also writes changed jobs to the state cache every
`CACHE_SAVE_S` (60 s) and on exit, which bounds what a killed TUI loses to the
parse it had done.

Rejected: parsing on the main thread at mount (nothing appears until the last
job is read, the measured 5 s stall); painting only at the end of a scan (a
long scan shows `not run` rows throughout); writing the cache only on exit (a
killed TUI loses every parse it made).
