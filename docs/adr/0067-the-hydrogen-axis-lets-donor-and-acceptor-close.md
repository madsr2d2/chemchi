# The hydrogen axis lets donor and acceptor close

## Status

Accepted. Amends ADR 0065: a Transferred hydrogen's donor–H distance ends at
its broken target, not at the start's H···acceptor distance. The full OptTS
stage's non-convergence, measured below, is left open: recomputing its
Hessian every 5 cycles was taken and then withdrawn, because it charges every
OptTS for the minority that does not converge, at a cost not yet measured.

## Context

A scan audit read the grid route's own records before any pruning benchmark,
since a gold standard built on a flawed scan carries its flaws.

**The hydrogen axis.** ADR 0065's axis moves H···acceptor from the start's
distance to the H–Y covalent sum and donor–H from the start's distance to the
start's H···acceptor distance, in lockstep. The two distances then always sum
to the start's value, about 3.1 Å, so donor and acceptor stay apart all along
the axis. A proton transfer passes them close: at the saddle that SCINE
Chemoton's NT2 found for the H₂O₂ + 1,3-diacetoxyacetone perhydrolysis from
the same start, donor–H and H···acceptor are 1.30 and 1.22 Å (a sum of
2.52 Å), where the grid's guess sat at 1.57 and 1.57 Å. The grid's guesses on
that model system lay 46–65 kJ/mol above the saddles OptTS reached from them,
which is why ADR 0065 needed a 100 kJ/mol guess margin.

**The full OptTS.** Across the 61 TS-tools entries of the exhaustive grid run
(17,983 full OptTS jobs), 3,668 (20%) ran to `MaxIter 300` without converging,
and on the model system 28 of 65 (43%). Non-convergence was the largest reason
a grid gave no saddle: it stood in 1,543 of the 2,656 TS-tools grids that
never passed the gate, and in 25 of the model system's 32. A non-converged job
wandered a flat surface along a very soft mode, its gradient just above the
threshold, on Hessian updates alone.

## Decision

- **Donor end.** A Transferred hydrogen's donor–H distance runs from the
  start's value to its broken target, 1.6 × the donor–H covalent sum (the
  target every broken bond in the grid has), and never past the start's
  H···acceptor distance. Both bonds still move in one concerted scan, which
  ADR 0065 chose over driving H···acceptor alone.
- **H–H donor.** When the donor atom is itself a hydrogen (H₂ adding across a
  centre), both hydrogens drive the one H–H bond and it stretches far at the
  saddle, so its end stays the start's H···acceptor distance. With the broken
  target (0.99 Å) the H₂ + SiH₂ insertion's guess rose from 44 to 161 kJ/mol
  and its grid lost the H atom.
- **No Hessian recomputation yet.** The full OptTS keeps its update-only
  Hessian until the interval and a retry-only scheme are measured on jobs that
  converge as well as on those that do not.

## Consequences

Measured from the same starts and guesses:

- **Model system**, the 8 grids of c39, c40, c161 and c166: the guess-to-saddle
  gap fell from 46–65 to 6–10 kJ/mol (17 and 30 for c166's two starts), and
  every grid found the same saddle. One of c166's starts now finds c166's own
  enolisation instead of drifting to the dioxolanylium.
- **TS-tools**, the 15 entries whose own grid failed: 5 (R42, R48, R49, R60,
  R64) are now found by their own grid; the others drive no Transferred
  hydrogen and are unchanged.
- **Recalc_Hess 5**, tried on 24 non-converged full OptTS jobs (12 model
  system, 12 TS-tools): 18 converged and 10 passed the gate, where none had,
  at three times their run time (423 s against 1,294 s). Locking the followed
  mode on the driven bond (`TS_Mode {B i j}`) converged 7, and both together
  16. The converged jobs that fail the gate ended at a minimum or on another
  mode, which is the guess's fault, not the optimiser's. Its cost on the 80%
  that converge without it was not measured, so it is not adopted.
- The skill's multilevel advice not to use `Recalc_Hess` stands: it concerns a
  floppy host's noisy Hessian block under QM/MM, not a GFN2 OptTS of a small
  system.
- The guess margin stays at 100 kJ/mol until the gaps are measured beyond these
  8 grids.
