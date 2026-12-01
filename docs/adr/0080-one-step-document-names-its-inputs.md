# One step document names the inputs of what it derives

## Status

Accepted; amended by ADR 0081, under which each grid record names the
reference it was measured from instead of a saddle's height being rewritten,
and by ADR 0082, under which every pool, not only a supplied one, has a
record in `pools` and the reference names that record's identity.
Amends ADR 0059: the Consent block is a section of `step.json`, a
document always carries one, and no command reports `consent: not recorded`.
Amends ADR 0028: a supplied pool's record is a section of `step.json`, and a
changed pool is told by the identity the reference names, not by a separate
digest comparison.

## Context

A step kept one file per decision: `candidates.json`, a `c<rank>/set.json`
per Candidate, `plan.json`, `reference.json`, the consent block inside the
Candidates, and a supplied pool's `provenance.json`. Neither derived record
named the input it was made from, so each outlived it. A second `pot propose`
rewrote the Candidates and left the plan, and a plain `pot ts` then ran the
old plan: grids of Candidates the document no longer named started, and new
Candidates got no grid. `pot ts --refresh-crest` rebuilt the pool and kept the
reference, so every height shifted by the change in the lowest conformer's
energy. A database alone would not have fixed either: the cause is a derived
record that does not name its input's version.

## Decision

- **One document.** A step holds `step.json`, schema 1, with the sections
  `partners`, `candidates`, `consent`, `pools`, `plan`, `reference` and
  `parent`. Each partner carries its role, substrate or catalyst. It is
  written whole by one writer at a time, a temporary file replaced over it.
- **The plan names its Candidates.** The plan section lists the set
  signature of every Candidate it was made from. A `pot propose` that writes
  another set drops the plan, so the next `pot ts` replans; the same set
  keeps it byte for byte. Replanning is cheap and the plan is part of the
  document, so this replaces the warning that was considered.
- **The reference names its pools.** Each reference partner carries the
  identity of the pool its energy was read from: the digest of a supplied
  pool's or a search's conformers file, of a `conf` ensemble's members, or
  of a rigid partner's own molecule. A plan whose pool no longer has that
  identity measures the reference again, and moves every recorded saddle
  height with it.
- **No per-Candidate set file.** `changes --against` and `derive --from-set`
  read a Candidate from the step document (`--candidate N`), `derive`
  resolving it onto the geometry it writes; `pot propose --mapped` and
  `--product` write their one Candidate into the document; `--pick` is gone.
  `pot propose --resolve` still writes an encounter complex's resolved set
  file, which belongs to that complex, not to the step.
- **Older folders are refused.** A folder holding `candidates.json`,
  `plan.json`, `reference.json`, a `c<rank>/set.json` or a pool's
  `provenance.json` is refused, naming the file, with `rerun in a fresh
  folder`.

## Consequences

A derived section can no longer outlive its input without a reader seeing
it, and the step has one file to read. The cost is that a replan after a
re-propose starts its grids from nothing in the plan: a grid the old plan
listed that the new set also holds is planned again, and its finished folder
is reused as before. An orphaned saddle of a dropped Candidate is still read
and shown, answering to no Candidate.
