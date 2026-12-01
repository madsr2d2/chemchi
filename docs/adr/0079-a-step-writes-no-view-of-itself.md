# A step writes no view of itself

## Status

Accepted. Supersedes in part ADR 0061: the ranked projection stays, and its
`ts/` folder and `ts/index.json` go. Supersedes in part ADR 0024: the route
no longer writes `reactions.md`.

## Context

A pot step wrote three views beside its records: `reactions.md`, the table of
reactions found, and the ranked `ts/` folder of links with its `ts/index.json`.
Each was rewritten whenever a tier ended, each had its own writer, its own
failure modes and its own tests, and each could disagree with the records it
was drawn from when a run stopped between them. A person and an agent were
told to read the step through `pot status` anyway, which already built the
same ranked projection from the records, never from the view.

## Decision

- **No view file.** `pot ts`, with or without `--plan-only`, writes no
  `reactions.md`, no `ts/` and no `ts/index.json`. A tier that ends still
  rewrites `species.json`, which is a cache `pot species` and the pot-level
  queries read, not a view.
- **`pot status` is the only reader.** A step's `pot status` prints every
  saddle by its provisional `ts-NN`, in one order by height, with its
  height, IRC-local barrier, Candidate, TS job with every imaginary mode, and
  IRC ends, an unranked one with why beside its number (Later step, Not
  connected, unverified, H atom lost, no change of bonds, no height); and
  under each saddle the
  passes the merge folded into it, with their modes. Its `--json` carries the
  same as `ranked`, `unranked` and `merged` (status schema 10).
- **The projection is unchanged.** Classes, the rank order and the named
  errors are ADR 0061's.

## Consequences

- Browsing a finished step's saddles as folders is left to a later prune of
  the step into numbered saddle folders; no symlinks are kept for it.
- The route table's prose (its reaction headings, Seed set and known-limits
  section) is gone with it; the skill states the limits of an xtb exploration.
