# Every TS is measured from the separated partners

Superseded in part by ADR 0064: the product screen whose helper it names is removed, and the Energy ceiling judges a TS guess's barrier.

An exploration's table used to headline each reaction by E(TS) − E(RC), the
barrier from the lower end of that TS's own IRC. That number is local: a step
between two deep minima reads high, and a step out of a loosely bound complex
reads low, so rows from different starts and Candidates cannot be compared.
One exploration of benzyl alcohol + DMDO showed how far apart the two scales
are: R10 read +306.2 kJ/mol from its own RC and +60.8 against the separated
partners, while R2 read +57.7 and +38.3. The local scale also rewarded a
saddle that connects to nothing: R10 ranked second on the common scale and
its IRC reached neither the reactants nor a product in a connected route.

The table now measures every TS from one zero, the **separated partners**:
E(TS) − E(partners), electronic GFN2-xTB energies in the run's solvent.
Negative values are allowed. The local barrier is kept beside it as the
**IRC-local** barrier, labelled as such, because it still says what the IRC
did. A free-energy barrier against the separated partners is refinement's,
not this table's.

The reference is written to `reference.json` in the Reaction folder, so
`candidates.json` keeps its schema and an existing folder can be read. Each
partner contributes its own energy: a flexible partner's lowest CREST
conformer, read directly from its finished CREST job and not optimised
again, and a rigid partner's internal xtb optimisation in a temporary
folder, as the product screen runs one, the first time it is needed. The
file records each partner's source and energy, the level and solvent, and
their sum. `--push` and `--ts` make it when the folder holds an optimised EC
or a TS and every flexible partner's CREST job has its lowest energy;
`--status` only reads it, and `--screen` never makes one, since a flexible
partner has no CREST job before docking. When it cannot be made -- an
unfinished CREST job, an xtb failure, a partner with no SMILES -- no file is
written, `explore.md` says why on its Reference line, heights read blank,
the IRC-local barriers still show, and the next call tries again.

A species is the multiset of molecules at an IRC end, each molecule its
connected bond graph with atoms unmapped, compared by graph isomorphism. A
step is the unordered pair of its two ends, so a step and its reverse are one
step and their TSs are listed together. Each step is marked:

- **first**, when one end is the reactants;
- **later**, when one end is an end of a connected step, naming that step;
  connection is read through chains, so a later step's own later step is
  still connected;
- **not connected**, otherwise.

The top level of the table is the product: every species other than the
reactants that ends a connected step, intermediates included. A product's
headline is the lowest, over connected routes from the reactants, of the
route's highest TS height, and products sort by it; a product with no
connected route comes last, with no headline. A step shows both ends'
complex energies against the partners (the screen's separated-products
energy stands beside its product), the step's IRC-local barrier, its height
for a first step only (a later or not-connected step's start is not the
partners, so its height is hidden and its state stands as a mark; ADR 0031),
and every distinct TS with all its imaginary modes, its Candidate and its
Seed set. Species are named by enumeration's bond-order assignment's SMILES,
computed by the CLI, or by formula when no assignment is given (amended
2026-11-16, below). The header counts first
steps, `TS found` and reactions, and the file closes with each connected
step's Seed set to refine.

The whole exploration reads in kJ/mol: the table, `--status`, the push peak
and the ceiling, which the screen prints at +125, +250 and +375 with +250
recommended. `candidates.json` keeps its kcal/mol and its old ceiling in the
file, converted at the edges; `STATUS_SCHEMA` 3 marks the changed unit of its
peaks.

Every tier rewrites `explore.md` from what the folder holds, so a `--screen`
or `--push` run again in a folder that already holds TSs still lists them.
The file holds facts only: an agent's interpretation goes in the
conversation, since the next tier would overwrite it.

Amends ADR 0013's statement that the Reactant complex is "the reference the
barrier is measured from": the RC is still the IRC-local barrier's
reference, and the barrier's reference for an exploration's headline is the
separated partners. ADR 0013's reasons for docking at GFN and for the EC
being a biased starting structure stand.

Rejected:
- **Keeping E(TS) − E(RC) as the headline.** It is not comparable across
  starts, and a low value between two unrelated minima reads as a reaction.
- **A per-row column for the lowest docked complex.** It adds one constant
  to every row; the table states it once, on the Reference line, labelled
  electronic energy with no entropy.
- **Making the reference in `--screen`.** A flexible partner has no CREST
  job before docking, so the screen cannot know its energy; `--status`
  starts no job, so it only reads.
- **Writing the reference into `candidates.json`.** Its schema is a
  contract, and existing folders must stay readable.
- **Recording a TS with an unreadable IRC end nowhere.** It passed the gate
  and cost a search; it is listed in its own group, as not connected, and
  `TS found` counts it.

## Amended 2026-11-16: RDKit is a dependency

This file said species are named by SMILES "computed by the CLI because the
core never imports `build`, or by formula when no assignment is given or RDKit
is missing". RDKit is a declared dependency (ADR 0058) and cannot be missing,
and the core now imports `build` lazily inside the functions that need it
(`core/explore_screen.py`, `core/reads.py`, `core/explore_plan.py`). A species
is named by its SMILES when an assignment is given and by formula otherwise.
