# A charge-separated product is not an enumerated Candidate

Superseded in part by ADR 0064: the Concerted scan it amends is replaced by Coordinate grids; the charge-separation rule is unchanged.

## Status

Accepted. Amends ADR 0020's enumeration rule and ADR 0024's charge-free
Concerted scan. Does not change `MAX_DEGREE` or the given-product paths.

## Context

A product RDKit can sanitise can still be a molecule no chemist would draw.
On a 130-atom host–guest system, in a first reaction, Candidate `c1` forms a
bond to one oxygen of the reagent without breaking that oxygen's bond to the
reagent's other oxygen. That oxygen keeps both old bonds and gains one, so RDKit
makes it `[O+]` and balances the molecule's −1 by reducing a remote carbonyl
to `[C-]–[O-]`. `c2` and `c5` are the same pattern. In a second reaction of
the same system, `c3` forms two bonds to one reagent oxygen and leaves two
alkoxides; `c2` is the same with a double-bonded `[O+]=O`. The degree prune
passes all of them because `MAX_DEGREE["O"] = 3` deliberately allows oxonium; the product step passes them because RDKit's
valence model accepts the charge-separated assignment.

Three checks were measured against the 78 TS-tools reference reactions that
fit the default bounds (2 forming, 3 breaking, 5 changes):

- **No atom gains or loses two bonds in one set.** It misses the first reaction's `c1`,
  the live top-ranked case, entirely: `c1` gains one bond on one oxygen. It also removes
  9 references — R39, R60, R69, R70, R72, R88, R89, R92, R93 — e.g.
  `SiH2 + H2 → SiH4`.
- **Formal charge only on O+, N+, S+ and not C−.** It removes the first
  reaction's `c1/c2/c5` but not the second reaction's `c2/c3`, and it rejects CO (`[C-]#[O+]`,
  R39/R60) and the nitrile ylides `[C-]=[N+]` (R64/R65/R72).
- **A per-atom valence check.** It removes 15 references: CO's O+, the N+ of
  R1/R3–R13, and P(V) of R66/R88, among others.

The measure that separates the cases is **charge separation**: the sum of
absolute formal charges, with every bonded pair of opposite charges counted
as neutral. The five bogus Candidates measure 3 against the partners' 1; the
three kept Candidates (`c3/c4` of the first reaction, `c1` of the second) measure 1 against 1. All 78
in-bounds reference products measure no more than their reactants (in fact
0), and CO, ylides, N-oxides, sulfoxides and B/N adducts pass because their
opposite charges are bonded.

## Decision

- **The rule.** A product is kept only when its Charge separation does not
  exceed the partners' own. A bond between opposite charges neutralises the
  pair whatever its bond order (`[C-]#[O+]` counts as neutral); a charge
  separated across the molecule or an ion pair counts in full. The partners'
  own separation is read from their own bond graph at the run's total charge.
  A neutral homolysis is retried as a radical pair when RDKit's charged
  assignment is over the limit, so a dissociation or ring opening is not
  mistaken for an ion pair.
- **Both enumeration paths.** One-partner and two-partner enumeration use the
  same check. `--product` and `--mapped` do not: a given product is always
  found, even when it would be refused as a proposal.
- **The refusal is visible.** `propose --enumerate` prints
  `pruned: N charge-separated` after its Candidate count when N > 0. It
  counts refused Candidates -- every set for one molecule, one per symmetry
  class for two partners -- not change sets or product fragments, and is not
  written to `candidates.json`.
- **One measure.** The Concerted scan's charge-free test uses the same charge
  separation, so a product whose opposite charges are bonded (CO, an N-oxide)
  is charge-free, while a separated ion pair or a remote zwitterion is not.
- **The degree table is unchanged.** `MAX_DEGREE["O"] = 3` stays; a real
  oxonium is not the defect.

## Consequences

A free enumeration no longer proposes a remote zwitterion or a separated ion
pair, so a legitimate betaine that no bond of the set touches is not
proposed; `--product` and `--mapped` can still express it. Candidate counts
fall and the ranks after a refused Candidate renumber. All 78 in-bounds
references are still proposed, measured against the reference products. CO,
N-oxide and ylide products become eligible for a Concerted scan, where before
they were skipped as charged. The benchmark's full candidate counts are
re-measured outside the landing gate.

A compact fixture reproduces the defect: `[O-]CCOOC(=O)C` over `a0 a3 a4`,
at one forming bond and no breaking bond, keeps the local `[C-]-[O+]`
addition and refuses the remote `[C-]([O-])` one; with one breaking bond the
two clean form-and-break products are kept beside the local addition.

## Rejected

- **A structural rule (no atom gains or loses two bonds).** It misses the first
  reaction's `c1` and removes 9 in-bounds references.
- **A per-atom valence rule.** It removes 15 in-bounds references, including
  CO and P(V).
- **Rejecting C−.** It removes CO and the nitrile ylides.
- **Changing `MAX_DEGREE["O"]` to 2.** It removes legitimate oxonium products;
  the degree is not the diagnosis.
- **Silent pruning.** The #286 rule is that a skipped Candidate is never
  silent.
