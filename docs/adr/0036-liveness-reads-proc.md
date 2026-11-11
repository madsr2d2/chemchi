# Liveness reads /proc, with psutil only where it is installed

Whether a job's ORCA, xtb or CREST process is alive is read from `/proc`:
the process table, its names, working directories and command lines. psutil
remains a fallback for platforms without `/proc`, and is used only when it
happens to be installed.

Every refresh asks this one question, so a third-party package answering it
was a hard requirement of the core and of an agents-only server. On Linux the
answer is three small files per process, in the standard library the core
already uses; the fallback keeps another platform working without making the
package need it.

Rejected: psutil as the only source (a run-time dependency for one question);
signal 0 alone (a pid can be reused, and a stopped process is not a running
one).
