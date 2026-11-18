# The parser cache is versioned JSON

Parsed job state is cached on disk at an offset into the output, and an entry
is used only when its `version` is this build's `CACHE_VERSION`, its record's
type is the one the caller reads into, and the log is the same file (inode) and
at least as long as the entry's offset -- a re-run replaces or truncates it.
The entry itself is the parsed record as JSON, with a tag for what JSON cannot
hold (a `Path`, an `array`, a tuple, a set, a deque and a dataclass). Any
failure to read, decode or check an entry is "no entry": the log is parsed from
zero and the entry replaced silently, so the cache can make chemchi faster but
never make it fail.

ADR 0037's source hash made an entry depend on the source text of every parser
module. It could not be forgotten, but it could not be read either: the key
changed whenever a comment or a formatting change landed, discarding every
entry for a file that had not changed, and an entry was a pickle, so a record
whose fields moved under it unpickled into the wrong shape rather than being
refused. The version number is the deliberate signal ADR 0037 rejected, and
`test_the_cache_version_and_record_shape_stay_in_step` pins it to a digest of
every record dataclass's fields and annotations: a field added without a bump
fails a test, where a source hash only made the cache slower. An entry written
in the old pickle format is not read at all, and any entry at the same key with
another suffix is removed when the new entry is written.

The inode and length checks stay, because they are about the log rather than
the parser: an output that was replaced or truncated has been parsed under
another file, and its offsets mean nothing. A parser inside a block still saves
nothing, since a partial parse is not a record.

Rejected: keeping the source hash beside the version (the hash is what
discarded entries for unchanged outputs); trusting the pickle's own shape (an
unpickled record with new fields either fails loudly or silently loses them);
and a timed expiry (the output does not change with the clock).
