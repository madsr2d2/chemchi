# Neutral partners propose no ion pair

## Status

Accepted. Narrows the stabilised-zwitterion exception to ADR 0030's
charge-separation rule. Does not change `--product` or `--mapped`, which
are always found.

## Context

ADR 0030 refuses an enumerated product whose Charge separation exceeds the
partners' own. A later exception admits, with a solvent and for a set
forming and breaking at most one bond each, one extra closed-shell
heteroatom `(+1, −1)` pair. It was written for the stepwise intermediates of
an ester's neighbouring-group ring closure (a 1,3-dioxolan-2-ylium alkoxide)
and for tetrahedral adducts, all of which hold both charges in one molecule.
The same test also admitted a pair split over two fragments: acetate +
ammonium from acetic acid + ammonia.

In the 2026-11-29 role-play runs, agents met such ion pairs as top-ranked
Candidates from neutral partners, after `propose` had printed
`pruned: N charge-separated`. One was benzoate + an O-protonated
hydroperoxide from perbenzoic acid + benzyl alcohol. They read the prune line
as a promise that none were left, and spent turns ruling the ion pairs out
by hand.

## Decision

- From partners whose own Charge separation is 0, the extra pair must sit in
  one product molecule. A pair split over two fragments is an ion pair and
  is pruned with the other charge-separated sets.
- Partners that already carry a separation (an anion, a zwitterion) keep the
  rule as it was.

## Consequences

Neutral partners no longer propose a proton transfer or an ionic group
transfer as a Candidate. One that matters can still be asked for with
`--product` or `--mapped`. The `pruned` count grows by those sets. The
intramolecular zwitterions the exception was written for are still proposed.
