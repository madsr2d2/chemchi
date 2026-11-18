# A campaign composes explore folders into one route, layer by layer

## Status

Draft. Written for a grilling; not accepted. Nothing is to be implemented from
this record until that grilling settles the open questions below.

## Context

An exploration answers one question in one folder: the reactions of one
molecule, or one pair, from one start, at one composition and charge. The
folder's route table groups its saddles by product and, where it can, gives the
cheapest connected route inside that folder.

A real study is not one folder. A product of one exploration becomes the start
of the next, usually through a protonation or tautomerisation state job: a
product is deprotonated, explored, protonated, tautomerised, deprotonated
again and explored again. In the session that produced this record, four such
generations were strung together by hand, and the question "what is the route
from the starting material to this product, and how high is it?" was answered
by a throwaway script: a species graph from the IRC ends, a minimax path, and
absolute TS energies against one start.

The per-folder route table cannot see the folder next door. That is the gap.

## Decision

- **A campaign is a named set of members.** Members are explore folders and
  state jobs: deprotonate, protonate, tautomerize, and a hand-supplied
  structure. A campaign references its members; it never copies, moves or
  rewrites a job folder.
- **Two node kinds and two edge kinds.** A species (a molecular graph and a
  charge) is a node. A **reaction edge** is a verified saddle from an explore
  folder, carrying its two species ends and its TS energy. A **state edge** is
  a protonation, deprotonation or tautomerisation link between species; it has
  no single TS.
- **A route stays inside one composition layer.** A route from A to B requires
  A and B to share composition and charge. A state edge is a preparation edge,
  reported as a prerequisite, never as a barrier. No proton chemical potential
  is invented to turn a deprotonation into a barrier.
- **Heights are absolute, against one chosen start.** A route's heights use the
  stored absolute energies at the campaign's level and solvent. The start is an
  explicit species conformer (the layer's entry, or the campaign's start on
  request). The headline is the lowest, over connected routes, of the route's
  highest TS above that start — the same minimax the per-folder table uses.
- **Membership is inferred where provenance allows.** An explore partner and a
  derived CREST job already name their parent in their provenance line; a
  campaign may be built from a folder by walking provenance. `campaign add`
  covers what provenance cannot express, and a state edge whose parent is a
  supplied structure must be declared.
- **The query is a selected product.** `campaign route --to JOB[:POINT]` maps
  the selected geometry to a species and reports every connected route from the
  layer's start, cheapest first: folder, saddle, reaction, TS above the start,
  imaginary mode. A product with no connected route reads `no connected route`,
  never a blank or a local number.
- **The campaign is bookkeeping, not a decision-maker.** It chooses no product,
  region, ceiling, state change or level. Those remain the person's, through
  the same consent points; the agent may propose.
- **Ownership is the campaign's own output only.** The campaign reads members
  and writes its own manifest or view. A missing, moved or changed member is a
  named error, never a silent skip.

## Open questions for the grilling

1. **The layer rule.** Is "same formula and charge" the right boundary? A
   tautomer has the same composition but is not the same species, and a
   tautomerise job is a thermodynamic search, not a path. Is a tautomer hop a
   zero-barrier edge with the species' energy difference, or a preparation edge
   like a protonation? What stops a route teleporting to a high tautomer?
2. **The energy of a state edge.** Two compositions have no common electronic
   reference. Does the campaign report only the two species' energies
   separately, or a deprotonation energy at the same level (a proton affinity,
   not a free energy)? May an explicit experimental or computed proton reference
   enter later, as a declared input rather than a default?
3. **The start.** The layer's entry conformer, the lowest conformer, or the
   person's selected conformer? A route's headline moves with the start, so the
   choice must be written down with the answer.
4. **Membership and provenance.** How much is inferred from the free-text
   provenance line? Is a structured provenance record (see the typed provenance
   work) a prerequisite, or does the first cut take an explicit manifest only?
5. **The dependency on the per-folder route.** The campaign needs the
   per-folder product/route model. The current writer emits the old reaction
   table, not the product/route table. Is the campaign blocked until that is
   settled, or does it build its own species graph from the IRC ends?
6. **The manifest.** A `campaign.toml` in a campaign folder, a folder
   convention, or no file at all (inferred on every query)? Who owns it, and
   what is its crash and overwrite contract?
7. **The query surface.** `campaign route` only, or also a campaign view in the
   TUI that marks the cheapest route on the chart? How does a TUI selection
   become the target without a hand-copied atom list?
8. **Scale and caching.** A campaign of many folders must not re-read every
   scan on every query. What is the campaign index, what invalidates it, and is
   it owned output like `ts/`?
9. **Alternatives.** Is a campaign the right object at all, or is a single
   global species graph over a folder tree (with provenance as its edges),
   queried without a manifest, the smaller thing that answers the same
   question?

## Consequences

- The campaign is a read layer over outputs that already exist; it adds no
  chemistry and no new level.
- A route that crosses a state change is reported as a sequence of layer
  routes, with the state edge named. The barrier number is defined only inside
  a layer; the cross-layer part is preparation.
- The per-folder route table remains the owner of its own route. The campaign
  reads it; it never rewrites it.
- The feature waits on the per-folder route model and, if provenance is walked,
  on a provenance form that can be parsed without guessing.
