# One grid record names its inputs

## Status

Accepted. Amends ADR 0080: the reference names its pools as before, and a
changed reference no longer rewrites each saddle's height in place; each grid
record names the reference it was measured from. Amends ADR 0061: the ranked
saddles are numbered from 0 (`ts-00`). Amends ADR 0027: a molecule's pool
lives in `pools/A/`, whatever its source. Amended by ADR 0084: a pruned step holds every grid's record
in its step document.

## Context

A grid kept five records, each written by its own step of the route: the
scan's `grid.json`, the Candidate it answered to in `answer.json`, the attempt
standing in `full/` in `full/attempt.json`, the gate pass in `pass.json` and
the saddle in `saddle.json`, with a stepped-aside attempt's pass and saddle
moved under `attempt-<n>/`. None named what it was built from. A grid whose
axes changed under the same name read the old scan's frames as its own; a
reference measured again rewrote every `saddle.json` in place, and a guess
barrier stayed measured from the old zero; and an attempt was its place in
the guess list, so a list that changed since paired an attempt with another
guess. The step's other folders were named for how each pool came about
(`pool/`, `crest/`, `conf/`) and its starts `aligned/`.

## Decision

- **One record per grid.** `grids/<name>/grid.json`, schema 2, holds the
  grid's answer, its scan outcome, the attempt standing in `full/`, every
  stepped-aside attempt, the gate pass and the saddle. One writer at a time
  merges a section into it, the whole record replaced over the old.
- **It names its inputs, and a reader compares them.** The record names the
  grid's start, ordered Drivers and axes: a grid whose plan names other axes
  runs again from an empty folder. It names the reference its heights and
  guess barriers were measured from: a record measured from another reference
  is measured again from its stored energies, in memory by a reader and on
  disk by the next `pot ts` before any grid writes, and nothing reruns. Each
  attempt names its guess point (the grid's own scan or its long-donor
  rescan, and the point): an attempt is matched to its guess by that point.
- **The record survives what it summarises.** It is kept rather than derived
  from the scan files each time, because a pruned step keeps no scans.
- **The layout.** A partner's pool is `pools/<label>/` (a supplied search, a
  CREST search or a rigid molecule's ETKDG members), the CREST consents
  `pools/consent.json`, the Aligned ECs `starts/`, and the grids `grids/`. A
  folder holding `scans/`, `pool/`, `crest/`, `conf/` or `aligned/`, or a grid
  record of another schema, is refused with `rerun in a fresh folder`.
- **The status names the saddles by height.** `pot status` numbers the
  ranked first steps from 0 as provisional `ts-NN` numbers, in height order,
  with their quality flags, and each saddle's intrinsic barrier beside its
  height (`STATUS_SCHEMA` 11).

## Consequences

A grid can no longer outlive its axes or its reference without a reader seeing
it, and a pot step's folders say what they hold. A render reads each grid
record once and serves every reader from that read. The ETKDG ensemble, a
supplied search and a CREST search share the one pool folder; a step that
switched a partner's source keeps the files of both there until the pool
record settles which one the pool is.
