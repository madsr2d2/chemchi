# A Driver set is gridded once

## Status

Accepted.

## Context

A Coordinate grid drives its Candidate's Drivers (one atom pair, or two) from
its starts. The Candidate's other changes, its Consequences, are never
driven: the scan finds them, or a different reaction, by itself. Many
Candidates share their Drivers and differ only in their Consequences, so a
plan that grids every Candidate scans the same coordinates again and again.
It does so from other starts, since each Candidate gets its own Aligned ECs
or pool members.

On the cf03ff7 gold standard (#580), every Candidate was gridded: 4,704 grids
for the ten TS-tools trees and 824 for the model system. Replayed with one
Candidate per distinct Driver set, and symmetry images not gridded:

| | grids | first steps under 150 kJ/mol | TS-tools references |
|---|---|---|---|
| TS-tools, every Candidate | 4,704 | 28 | 36 |
| TS-tools, one per Driver set | 1,633 | 27 | 36 |
| model, every Candidate | 824 | 16 | — |
| model, one per Driver set | 614 | 16 | — |

Which Candidate stands for a set matters. Within a shared Driver set, the
members' starts often reach different low basins (13 of 18 on the model
system, 58 of 87 on the Diels–Alder pair). Taking the lowest rank loses the
model system's 37.7 kJ/mol basin. Taking the Candidate that breaks the
weakest bonds keeps it.

The same study tried capping Candidates per Site pair and letting an agent
select Site pairs or Pairings (#563, #580). Neither beat a blind fill over
Driver sets at equal grids, so neither is part of this decision.

## Decision

- `explore --plan` grids one Candidate per Driver set. The key reads no
  geometry: each Transferred hydrogen by its H, acceptor and donor, each
  formed bond between heavy atoms by its pair, and, when the set has neither,
  its broken bonds between heavy atoms.
- The Candidate gridded for a set is the one whose broken bonds have the
  lowest summed Wiberg bond order, then the lowest rank. The orders come from
  one GFN2 single point per partner on its job's geometry. A broken bond
  missing from xtb's `wbo` file weighs 1.0. A partner whose orders cannot be
  read weighs nothing, so its Candidates fall back to rank order, and the
  plan says so.
- A one-molecule document's symmetry images are not gridded.
- `--every-candidate` grids every Candidate, as before, for gold-standard
  and benchmark runs.
- The plan prints a `driver sets:` line and carries `driver_sets` in its
  JSON. `--status` shows a Candidate that has no grid but whose Driver set a
  gridded Candidate holds as `same Drivers as c<N>`. That state is derived
  from the document and the plan's grids, so no record changes schema.

## Consequences

- A plan starts about a third of the TS-tools grids and three quarters of
  the model system's, with the same low-barrier chemistry on the replay.
- Start diversity no longer comes from duplicate Candidates. Each Driver set
  has its Candidate's starts (two by default). Whether a third start pays
  for itself is a question for live runs.
- A saddle any grid finds still counts toward every Candidate whose reaction
  it is, as drift always has.
- The generator is still the enumeration, used only as a feasibility check.
  Its products predict nothing about where a scan ends. A product-free
  valence rule would need new gold runs to judge.
