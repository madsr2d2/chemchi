# The per-root environment file also resolves orcamon's own binary

Amended by ADR 0025: the file read is the nearest `.orcamon.env` at or above the root.

`orcamon run` resolves a program from `--crest`/`--orca`, then `$ORCAMON_CREST`/`$ORCAMON_ORCA`, then the `PATH`. This ADR extends ADR-0005: the same `<root>/.orcamon.env` that sets the child's environment also supplies `ORCAMON_CREST`/`ORCAMON_ORCA` when the process environment does not, with the process environment still winning. The not-found message names the file.

Without this, a machine that keeps CREST outside the `PATH` (a versioned build under a home directory) forces every caller to pass `--crest PATH`, and an agent whose shell cannot export variables has no way to record it once -- it re-passes the path every call or re-discovers the binary by hand. The file already exists for exactly this "set it once, part of the root" reason; letting it name the binary is the same idea applied to orcamon's own resolution, at the cost of the env file no longer being purely the child's environment.

Rejected: a `find`-based binary search (slow and fragile); a separate config or `run --save` command (a new file to write and trust for one value); leaving it to the caller's shell (an agent's shell cannot export).
