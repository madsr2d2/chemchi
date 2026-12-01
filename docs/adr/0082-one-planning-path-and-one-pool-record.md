# One planning path and one pool record

## Status

Accepted. Amends ADR 0027: a lone molecule is planned as the single-partner
case of the two-partner planner, its ETKDG ensemble's members are written to
the pool's `conformers.xyz`, and the ensemble's identity is its pool record.
Amends ADR 0028: a supplied pool is one of three pool sources, recorded the
same way as the others. Amends ADR 0080: the reference names each pool by the
identity its pool record carries.

## Context

A one-molecule plan and a two-partner plan were two paths through the
planning tier, each deciding its own conformer searches, its own pool and its
own reference. The pools were read by three readers, one per source, and only
a supplied pool had a record in the step's `pools` section; a CREST pool was
identified by its ensemble file, an ETKDG pool by its members' energies and a
side file, `ensemble.json`. The plan named its pool sources in a vocabulary of
its own (`conf`, `crest/A`, `supplied`; `derived` and `rigid` for a pair), and
a partner whose source changed could leave a supplied search, a CREST job and
ETKDG members in one `pools/<label>/`.

## Decision

- **One planning path.** The planning tier settles every partner's pool, then
  the reference, the ceiling and the Candidates it grids, for one molecule and
  for two through the same functions. Only the starts differ: a lone
  molecule's are its pool members, a pair's each Candidate's Aligned ECs.
- **Three pool sources, one tag each.** `supplied` (a finished search copied
  in, `--pool`), `crest` (the step's own search of a flexible partner) and
  `etkdg` (a lone rigid molecule's ensemble). A rigid partner of a pair holds
  no pool: its own draft is its pose, and the plan names it `rigid`.
- **One pool record.** Each pool is recorded in the step's `pools` section,
  keyed by its partner's label: its `source`, that source's `inputs` (a
  supplied search's origin and recipe, the identity a CREST search was
  derived for, the molecule an ETKDG ensemble was built from), each frame's
  energy, the lowest, and the molecule's charge and multiplicity. Its
  `identity` digests the source, the inputs and the frames file, so a change
  of any of them is another pool, and the reference, which names that
  identity, is measured again.
- **One reader.** A supplied or ETKDG pool holds its frames in
  `conformers.xyz`; a CREST pool's are the search's own
  `crest_conformers.xyz`, read directly. Each frame states its energy first,
  and the reference reads a pool's lowest frame from its record, whatever the
  source.
- **One source per folder.** A plan whose source for a partner is not the one
  its folder holds moves that folder to the next free `pools/<label>.<n>`
  before it builds the new pool, as a refreshed search is moved.

## Consequences

`step.json` is schema 2 and `pot status`'s `pool` is named by partner for one
molecule as for two (`STATUS_SCHEMA` 12); a folder of schema 1 is refused with
`rerun in a fresh folder`. A pair's CREST pool now feeds the reference from its
ensemble's lowest frame rather than the log's `E lowest`; the two are the same
energy for a finished search. A refreshed search with the same inputs is
another pool because its ensemble differs, so the reference follows it.

Rejected: copying a CREST search's ensemble into `conformers.xyz`, which keeps
two copies of one file; and giving a pair's rigid partner an ETKDG pool, which
would change its starts.
