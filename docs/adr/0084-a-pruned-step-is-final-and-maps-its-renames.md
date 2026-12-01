# A pruned step is final and maps its renames

## Status

Accepted. Amends ADR 0081: a grid's record outlives its folder, held in the
step document's `pruned` section once the step is pruned.

## Context

A finished step keeps every grid's rows, outer scans, starts, failed
attempts and retried IRCs. One finished step measured 1.7 GB, 1.5 GB of it
row scans, for one verified saddle among 1,308 grids. What a person builds
on is the saddles: each one's full OptTS and IRC, and the records `pot
status` and `pot species` read. Deleting the rest moves the saddles' files,
and a job derived from one before then names the old path in its provenance
header.

## Decision

- **`pot prune` is explicit.** `pot status` offers it on a finished step
  with the bytes it frees (`STATUS_SCHEMA` 10); nothing prunes on its own,
  because deleting data is the person's call. It refuses a step whose route
  is running and one whose search has work left, and changes nothing then.
- **What stays.** `step.json`, `partners/`, `pools/`, and every saddle the
  gate passed, verified or not, flagged or not: its `full/` and `irc/` move
  to `ts-NN/`, the provisional number `pot status` showed beside it: one
  order by height above the step's reference, ranked or not, with the
  saddles that have no such height last. A pass the merge folded into a
  saddle has no folder of its own. `grids/`, `starts/`, failed attempts,
  `full-unconverged/`, `irc-short/` and the scratch files go.
- **The records stay readable.** Every grid's record moves into the step
  document's `pruned` section (`STEP_SCHEMA` 1), with what its deleted files
  said folded in: its attempts and each one's end, whether its OptTS started
  and its scan input was written, and a kept saddle's quality flags. Readers
  take these when the step has no `grids/` folder, so `pot status`, `pot
  species` and the pot-level queries read a pruned step as before, apart
  from paths.
- **Renaming carries a map.** `pruned.renames` takes each old
  `grids/<name>/full` and `irc` to its `ts-NN/`. A JOB argument, a
  provenance header and a pot endpoint naming a path inside a pruned step
  resolve through it, so a job derived before the prune still finds its
  source. A step's `parent` names a species, not a path, and needs nothing.
- **A pruned step is final.** `pot ts` and `pot propose` refuse it with
  `pruned: a wider search is a new step folder`.

## Consequences

A finished step shrinks to its saddles and its inputs, and what was built on
it before keeps working. Renaming without a map was declined: it breaks every
provenance header written before the prune. A pruned step cannot be resumed
or widened; that search is a new step folder.
