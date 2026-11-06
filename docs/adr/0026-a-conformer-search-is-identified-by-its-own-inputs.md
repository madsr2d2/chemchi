# A conformer search is identified by its own inputs

An exploration reuses a finished conformer search only when the search's own
`job.toml`, `job.xyz` and the version line in its `job.out` agree with the
inputs the plan would derive now: the partner's element order and geometry
(every coordinate within 0.001 Å), its charge and multiplicity, the solvent,
the runtype, both levels, and the search options that change the result. The
CREST version is reported and never refuses a reuse. Nothing else records the
search. One whose own files are missing is *unverified* and refused.

The consent to run a search is written to `crest/consent.json`, keyed to that
identity, so changing the partner, solvent or level asks again and a resume
does not.

The conformer search is the one step of an exploration that can cost hours,
and "is this the same search?" has to be answered from evidence. A record
written beside the job is a second truth: `derive --rerun`, a hand-edited
`job.toml` or a resumed run can change what CREST does while the record still
says the old thing. The job's own inputs cannot disagree with what ran, and
reading them makes every search this route has written — including those from
before the decision — verifiable instead of automatically unverified.

Rejected: a `search.json` written by `derive` (two truths to keep in step, and
every existing search becomes unverified); hashing or requiring the installed
CREST binary (the ensemble on disk is a result of the version in its own log,
so upgrading CREST afterwards must not force re-paying for it); and a
wall-clock estimate with a consent threshold (the price depends on the machine,
its memory and its threads, so a threshold would be a guess that can let hours
start unasked — consent is asked for every first derive instead).

A mismatch is a one-line refusal naming the field, the recorded value and the
current one; the search is never rewritten. `explore --plan --refresh-crest
A|B|all` renames the old search to `crest/<name>.<n>` and derives a new one —
the deliberate way past a mismatch, and the only thing that spends the hours
again.
