# The hydrogen axis lets donor and acceptor close, and a full OptTS that wanders is retried

## Status

Accepted. Amended by ADR 0069: a hydrogen grid that ends with no saddle that
changes a bond is scanned once more with ADR 0065's donor end. Amends ADR 0065: a Transferred hydrogen's donor–H distance ends at
its broken target, not at the start's H···acceptor distance. The full OptTS recomputes
its exact Hessian every 40 cycles, and one that does not converge runs once
more from its lowest-gradient cycle. Recomputing every 5 cycles was taken
first and withdrawn: it charged every OptTS for the minority that does not
converge.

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
- **Recalc_Hess 40.** The full OptTS recomputes its exact Hessian every 40
  cycles. Most full OptTS jobs that converge do so before the first
  recompute, so the setting reaches mainly the ones that wander.
- **One retry.** A full OptTS that does not converge steps aside as
  `full-unconverged/` and runs once more in `full/` from the cycle where its
  RMS gradient was lowest, recomputing every 20 cycles. A search that wandered
  a flat surface often passed nearer the saddle than where it stopped. The
  folder's presence spends the retry, so a resumed run does not retry twice;
  a further guess's attempt gets its own.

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
  mode, which is the guess's fault, not the optimiser's. It cost 2.6 times
  the run time of 24 jobs that converge without it, so it was withdrawn.
- **The scheme**, measured on 100 full OptTS jobs that never converged (28
  model system, 72 TS-tools) and 100 that do (30 and 70), each from its own
  guess, all three arms on ORCA's bundled xtb:

  | arm | never converged: pass the gate | wall | converge: pass | wall |
  |---|---|---|---|---|
  | update-only Hessian | 19 | 1,369 s | 90 | 423 s |
  | Recalc_Hess 20, retry | 49 | 2,682 s | 97 | 481 s |
  | Recalc_Hess 40, retry | 53 (44 first, 9 on the retry) | 2,425 s | 96 | 462 s |

  At 24 jobs per arm, intervals of 10 and 20 cost nothing on converging jobs
  and 5 cost 2.6 times; the retry from the lowest-gradient cycle with
  recomputation passed more gates (12 of 24) than from the last cycle (9).
  The route runs xtb through `XTBEXE` (a different 6.7.1 build), under which
  only some of these jobs failed to converge to begin with, so the absolute
  rates shift there; the comparison between arms holds.
- The skill's multilevel advice not to use `Recalc_Hess` stands: it concerns a
  floppy host's noisy Hessian block under QM/MM, not a GFN2 OptTS of a small
  system.
- The guess margin stays at 100 kJ/mol until the gaps are measured beyond these
  8 grids.
