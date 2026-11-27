# A campaign searches its verified species for a Target

## Status

Accepted (2026-11-27). Settled in a grilling on the H2O2 + 1,3-diacetoxyacetone
model system, where the person asked to "look for a dioxirane".

## Context

ADR 0062 composes explore folders into one campaign and routes to a target
given as a geometry. A person usually names what they want as chemistry
instead: "is there a dioxirane anywhere, and how do we get to it?". The
campaign could not answer that without the agent walking every folder's
species by hand.

Two shapes were possible: a goal-directed driver that plans and launches the
next generations until it reaches the target, or a deterministic query over
what is already verified. ADR 0062 already puts the person and the agent in the
outer loop and keeps `explore` deterministic and blind to intent.

## Decision

- **The search is a read-only query, not a driver.** `chemchi campaign target
  DIR` answers which verified species match a Target and how cheaply each is
  reached. It plans nothing and launches nothing. `explore` stays blind to the
  Target: no Candidate priority is biased toward a motif. When the target is
  not reached, the agent works backward from it to the nearest verified
  precursor and proposes the next preparation or exploration (it may scope
  `--atoms` to the closure atoms), and waits for the person's yes at every
  branch. It stops at the first reachable Target species and asks before
  looking for cheaper routes.
- **One subcommand both sets and queries the Target.** `campaign target DIR
  --motif NAME|SMARTS` or `--smiles SMILES [--mult M]` stores the Target in
  `campaign.toml`, replacing any earlier one, and lists its Target species;
  `campaign target DIR` with no query lists them for the stored Target.
  `campaign status` shows `target: … — not reached` or `reached, best X kJ`.
  The name is `target`, not `find`, because **Search** already names
  filtering the jobs list.
- **Two kinds of Target, never guessed.** A **motif** (`--motif`) is a
  catalogue name from `describe` or a raw SMARTS, matched as a substructure.
  An exact **species** (`--smiles`) is reduced to chemchi's connectivity graph
  (explicit hydrogens, charge = sum of formal charges, multiplicity 1 unless
  `--mult`) and matched by the same species id the campaign keys nodes by, so
  bond orders and where the charge sits do not matter.
- **Motifs match the perceived molecule.** A motif is matched against the RDKit
  molecule the species' SMILES is already made from (bond orders and formal
  charges perceived at the folder's charge), through the same matcher
  `describe --smarts` uses. The full catalogue (`ketone`, `ester`, …) works.
  A species whose perception failed is counted and listed as `not searched`,
  never skipped silently. Charge is not filtered: a pattern without charges
  matches every charge state, and each row reports its charge.
  - Rejected: matching on the connectivity graph alone. It searches every
    species but cannot express most of the catalogue, which relies on `=` and
    charges, and would split `describe` and the campaign onto two matchers.
  - Rejected: perceived with a connectivity fallback, because then one pattern
    means different things on different species.
- **Scope is the campaign's verified species.** Only IRC ends of verified
  saddles in explore members are searched. State-job outputs are not species
  nodes (ADR 0062). They appear as the start of the explore folder that
  follows. Unverified scan endpoints, Candidate targets and conformer pools are
  not searched: a structure that cannot be routed to would mislead. A motif in
  any fragment makes the whole species a Target species, and the row names that
  fragment.
- **Rows are ranked by reachability.** Each Target species carries its id,
  SMILES, formula, charge/multiplicity, layer, folders, lowest energy, best
  geometry, the first match's atom indices (1-based into that geometry) and the
  match count (all matches in `--json`). Rows are ranked by minimax route
  height from the campaign's default start, through the existing route
  machinery. Unreachable rows come last as `no connected route`. No match prints
  `no verified species matches`, with how many species and members were
  searched, and no near-miss guesses.
- **`campaign route --to` also takes a species id**, told apart from a geometry
  reference by its form. Anything that is neither is a named error.

## Consequences

- The target is durable: a later session or another agent reads it from
  `campaign.toml` and `campaign status`, not from the chat.
- Steering toward a target is skill text (`campaign.md`, "Searching for a
  target"), not code, so the inner engine stays reproducible.
- Early stopping (ADR 0072) can still cut a motif-forming bond change before it
  is tried. The remedy is an exploration scoped to the closure atoms, proposed
  by the agent, not a target-aware priority.
- Acceptance on the model system: a campaign of `H2O2-bridge-wide`,
  `ring-product-ketone-deprotonate` (deprotonate edge from `p28 minB`) and
  `ketone-anion-unimolecular`, queried with `--motif dioxirane`, ranks the
  ketone-C dioxirane anion `CC(=O)OCC1(CO[C@@](C)([O-])O)OO1` first, reachable
  at 193.7 kJ in the anion layer via the deprotonate edge. It lists the
  neutral `…OO1.O` dioxirane as `no connected route`.
- TUI surface stays with the campaign TUI ticket.
