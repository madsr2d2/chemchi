# A gas-phase saddle with an ion-pair end is no find

## Status

Accepted. Amends ADR 0068 and ADR 0069: a saddle ends its grid's guesses, and
spares a hydrogen grid the long-donor rescan, only when it is a Found saddle.
That means its IRC ends differ in a bond and, in a run with no solvent,
neither end is an ion pair.

## Context

The gold standard counts each verified saddle's IRC reaction as a basin, and
a pruned selection will be scored by the basins it still reaches. In the grid
against NT2 comparison on the model system, many grid-only basins were
charge-separated: zwitterions, and ends where a proton had moved to give
separated ions. Whether they are reactions or xtb artefacts decides what the
gold standard counts, so it was settled before any pruning work.

Each minimised IRC end is read by RDKit bond perception (`DetermineBondOrders`
over the package's one bond rule) at the system's total charge, and its formal
charges put it in one class. Across the 839 basins of the cf03ff7 gold trees:

| class | basins | first-step under 150 kJ/mol | TS-tools references |
|---|---|---|---|
| neutral | 537 | 29 | 32 |
| ylide (opposite charges on bonded atoms) | 140 | 6 | 4 |
| zwitterion (separated charges in one molecule) | 85 | 7 | 0 |
| ion pair (fragments with opposite net charge) | 7 with a solvent, 32 saddles in gas phase | 2 | 0 |
| unperceived (no valid bond orders) | 43 | 0 | 0 |

A first step's barrier is read from the partners' side of its IRC. (An
earlier count read every barrier from the IRC's forward end, which for a step
whose partners sit at the backward end is the reverse barrier; it gave 86
first steps under 150 kJ/mol where there are 44.) Three of the four ylide
references are BH₂NH₂, whose dative B–N bond is
formally charged. The model system runs in ALPB water, where a zwitterion
such as the 1,3-dioxolan-2-ylium alkoxide on its lowest reaction's stepwise
path is real chemistry. The TS-tools trees run with no solvent. An H bonded
to two heavy atoms at a minimised end, the literal "half-done proton
transfer", occurs in 2 basins.

## Decision

- Ylides, zwitterions (with or without a solvent) and unperceived ends are
  reactions like any other. The replay reports one recall over them.
- An ion-pair end is a reaction only when the run has a solvent. In a run with
  no solvent such a saddle is no find. The route treats it as it treats a
  no-change saddle: it steps aside when its grid has a guess left, and it does
  not spare a hydrogen grid the long-donor rescan. With no guess left it
  stands, and readers still list it.
- "Half-done proton transfer" is no class of its own: the zwitterion and
  ion-pair classes hold those ends.
- One classifier, `build/charges.py`, serves the route and the replay, and
  #573's Candidate filter may reuse it. That filter is unchanged here.
- No charge class enters `--status`, the saddles table, the JSON contract or
  the skill: every class but the gas-phase ion pair counts, so a label would
  only inform.

## Consequences

- The replay drops the 32 gas-phase ion-pair saddles: the gold standard holds
  812 basins (44 first-step under 150 kJ/mol: 28 on the TS-tools trees, 16 on
  the model system), and the 36 matched references
  are unchanged. The gold trees take the route's step-asides at the next
  rerun the scan work needs, not in a dedicated one.
- The route reads two IRC ends with RDKit for each verified saddle of a
  gas-phase run when it decides whether the grid goes on.
