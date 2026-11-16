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

## Amended 2026-11-16: RDKit is a dependency

The sentence "a third-party package answering it was a hard requirement of the
core and of an agents-only server" described a package with no third-party
tier. RDKit is now a declared dependency (ADR 0058), so the deployment
implication no longer holds. The `/proc` policy above is unchanged: it stays
the source because the answer is three small files per process, with psutil
only a fallback where it happens to be installed.
