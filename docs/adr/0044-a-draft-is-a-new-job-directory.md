# A draft is a new job directory; replacing a job keeps its old files as backups

`write_draft` copies nothing: it builds a fresh job directory from a source input's text, its geometry and a note. `write_replace` is the one write in place, and keeps the old input and geometry as `.bak` first. The rules below say what is inherited, what is refused and what is warned about.

`write_draft` copies nothing. It takes the source input's text, adds
`# orcamon draft: <note>` as a new first line and replaces the `*` geometry
with a `* xyzfile` line naming the XYZ written beside it. Of the source's
header, the draft keeps only the Provenance lines orcamon itself wrote, in
order, and never the source's Note: a draft does not inherit what its source
was for, but its lineage survives a deleted parent. Its own Note is what
`--note TEXT` gives, written one comment line per line of TEXT after the
Provenance lines and before the keywords. Only `* xyz` and
`* xyzfile` inputs are drafted, and only with the whole system's geometry;
anything else is refused before a directory exists. A quoted file beside the
source input (a `%moinp` guess, a Hessian) is not copied, only reported as a
warning: a draft never guesses at what else a job needs.

A draft does not have to inherit its source's run type (D7): `keywords`
replaces every `!` line with the one given, and a `%neb`/`%irc` block the new
keywords no longer run is warned about rather than copied silently.

`qm_atoms` (D5) rewrites the atoms of the input's first uncommented
`QMAtoms { }` list. An input without one is refused: take a multilayer job's
input with `derive --like JOB`.

Nothing a draft makes is ever written over: the draft directory must not exist
and its parent must, and the source job's files are read, never written.
`write_replace` is the exception (D15): it overwrites the source job's own
input and geometry in place, after keeping the old ones as `.bak`.
