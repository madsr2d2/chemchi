# The ranked saddles are one projection and an owned `ts/` view

## Status

Accepted. Adds to ADR 0024's route table; the reaction numbering of that table
is unchanged. Superseded in part by ADR 0079: the projection stays, and the
`ts/` view and its `ts/index.json` are no longer written. Amended by ADR
0081: the ranked saddles are numbered from 0 (`ts-00`).

## Context

The route table groups saddles into reactions, numbered by their lowest
height, and says nothing about one saddle against another: a person asking for
the lowest saddle read three tables. A folder of numbered links to the best
saddles is the obvious answer, and it is output the tool writes into a folder a
person also uses, so what it may overwrite has to be exact.

## Decision

- **One projection, ranked once per scan.** The saddles the route kept are
  classified once, in the first class that applies: unverified or no recorded
  reaction, H atom lost, no change, then their connection state
  (First step, Later step, Not connected, as the table reads them). A verified First step with a finite
  stored height is ranked by that height, which is the table's own
  `E(TS) − reference` (the lowest pool conformer for one molecule, never
  re-referenced here), then by the IRC-local barrier the table shows, then by
  the TS energy, then by scan name; a finite value precedes a null, and a
  nonfinite one is a null that never wins. Zero and negative heights are
  heights. A First step with no finite height is `no_height`. A folded pass has
  no saddle of its own and no rank. Two different records of one scan are a
  named error; identical ones count once. A verified record that names IRC ends
  it cannot read is a named error and never a missing row.
- **The index.** `ts/index.json`, schema 1, holds `ranked` (rows with `ts`, a
  1-based integer, never `rank`, which belongs to a Candidate) and the arrays
  `later_step`, `not_connected`, `unverified`, `h_atom_lost`, `no_change` and
  `no_height`, always present and sorted by scan. `--status --json` reports
  `ranked` from the same projection over the same records, and never reads the
  index back or writes the view (`STATUS_SCHEMA` 6).
- **The links.** `ts/<N>` is the relative symlink `../scans/<scan>`. The table
  gets a `ts` column, blank when unranked, and a reaction's heading ends `·
  ts/N` for its lowest ranked saddle. No scan folder, set or saddle record is
  renamed or written.
- **`ts/` is owned output.** It is rebuilt wherever the table is written, which
  is planning, a screen re-render, a finished TS run and an interrupted one.
  Before it changes anything the view validates that `ts/` is a plain directory
  holding only an `index.json` of schema 1 as a plain file, links in the
  generated form, and the one managed temporary name; anything else (a file or
  link in `ts`'s place, a link for the index, a numeric real file or folder, an
  unknown entry, another schema) is refused by name and left alone. Links are
  never followed and no folder is removed recursively.
- **Crash contract.** A rebuild removes the old index first, then the stale
  links, then makes the new ones, then renames a complete temporary index into
  place. A present index therefore describes a completed generation; during a
  rebuild there may be none. A write that fails is raised, naming `ts/`, and a
  retry repairs the view's own partial output, and only that. The folder's
  existing writer exclusion, the route's `route.pid`, is the only lock: the view
  adds none.

## Consequences

An agent reads `ts/1` or `ranked[0]` for the lowest First-step saddle. A
folder whose `ts/` someone else filled makes `--plan` and `--ts` fail after
the table is written, with the path named, instead of overwriting it.
Deferred: re-referencing a view after the reference changes (the table and the
view have the one authority, the stored height), a global merge of saddles
across reactions, and directory-level snapshot atomicity, which a link
directory cannot offer.
