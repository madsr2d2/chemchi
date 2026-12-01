# The Consent block records how each exploration input got its value

_Amended by ADR 0080: the block is the `consent` section of a step's `step.json`; every document carries one, and the migration of a document without one is gone._

_Amended by ADR 0065: `poses` and `conformers` left the names, since an exploration no longer docks; `candidates.json` is schema 5 and the block partitions five names. A schema-4 file's two names are ignored on reading._

`candidates.json` is schema 3. It carries a top-level `consent` object, last,
with the keys `supplied`, `defaults`, `unknown` and `crest_ok`. The first three
partition the seven names `bounds, region, starts, solvent, ceiling, poses,
conformers`, each list in that order.

## Decision

- `supplied` means the input was explicitly supplied at some point in this
  folder. It records explicitness, not a person's approval, and not
  necessarily where today's value came from. Once supplied, a name stays
  supplied across omitted flags and re-enumeration in the same folder.
- `defaults` is a known default choice this implementation made.
- `unknown` is an input with no default that was never supplied (the
  solvent), or whose history an older file never recorded. A schema-2 file
  has no block and is never given a reconstructed history: the first
  schema-3 write by any writer records every name as unknown, except the
  names the writing command actually knows (a flag it was given, or a known
  default it actually applies rather than re-reads).
- No `mode` key and no unattended flag: the block says what was supplied,
  and an agent's path is a skill rule, not a command mode.
- `crest_ok` names the partners whose conformer search has a recorded,
  identity-valid acceptance in `crest/consent.json`. Plan owns it.
- The bound flags default to `None` in argparse so a bound given at its
  default value (`--max-form 2`) can be told from an omitted one; they
  resolve to 2, 3 and 5 where they are used, and an explicit zero stays zero.
- The reader accepts schemas 2 and 3. The Bond-change set's schema stays 2.
  A schema-2 file read by a command is not recorded for that invocation, even
  though the command's own write migrates it to schema 3
  (`Candidates.entered_unrecorded`).
- A re-enumeration over a file that is neither schema 2 nor 3, that is not
  a JSON document, that lacks the Candidates' `partners`, `bounds` or
  `candidates`, or whose consent block is not a partition, is refused with
  nothing written: its provenance cannot be carried, and the base silently
  overwrote it.
- A re-enumeration resets the starts, ceiling and solvent values, so it
  records those as a fresh enumeration does, but it leaves the poses and
  conformers values in the docking request alone, so it keeps the
  provenance the file recorded for them: an unknown one is not turned into
  a default.

## Why

The unattended exploration path has no person to ask, so a later reader needs
to see which inputs a caller named and which were filled in. The three
consent points of an attended run cannot be reconstructed afterwards: a plan's
counts are durable consent for work, not proof of a separate question.
Inventing a history for an old file would present a guess as a record.
