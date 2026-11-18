# The parser cache trusts a parser-source hash, never a version number
Superseded by ADR 0056: the entry is versioned JSON under `CACHE_VERSION`, and an old entry is read as no entry.

Parsed job state is cached on disk at an offset into the output, and an entry
is used only when the log is the same inode and at least as long, and
`CACHE_KEY` matches. `CACHE_KEY` is a hash of the source of every parser
module, so a change to any of them invalidates every entry by itself.

The measured tree was 64 jobs and 667 MB of output whose full parse takes
seconds; without the cache every `chemchi ls` and every TUI start paid that
again for outputs that had not changed in days. A version number would need
everyone to remember to bump it, and the failure is silent: an entry read by a
parser that no longer matches its fields. The source hash cannot be forgotten,
and an entry that fails to read, unpickle or check is "no entry", never an
error -- the cache can make chemchi faster, never make it fail.

Rejected: a cache version constant (forgotten on the first parser edit); a
timed expiry (the output does not change with the clock).
