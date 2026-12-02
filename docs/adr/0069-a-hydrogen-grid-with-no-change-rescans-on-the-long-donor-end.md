# A hydrogen grid that finds no bond change scans once more on the long donor end

## Status

Accepted. Amends ADR 0067: the donor–H end at its broken target stays the
grid's first scan, and a grid with a Transferred hydrogen that ends with no
saddle that changes a bond is scanned once more with ADR 0065's donor end, the
start's H···acceptor distance. Amended by ADR 0070: a gas-phase saddle with an
ion-pair end counts as no bond change here too. Amended by ADR 0081: the long-donor scan's outcome is part of the grid's one `grid.json` record.

## Context

ADR 0067 moved a Transferred hydrogen's donor–H end from the start's
H···acceptor distance to its broken target, so that donor and acceptor can
close. Across the TS-tools quick set it gained 5 entries (R42, R48, R49, R60,
R64) and lost 2 (R7, R55).

Both losses have the same shape. With the shorter donor end the donor bond
stretches less per column, so the bottleneck's highest point moves to columns
where the acceptor bond is almost formed. From there OptTS falls to a minimum.
On R7 (a B–H hydride moving to N while B–B forms) the guess sat at N–H 1.18 and
B–H 1.75 Å, against the saddle's 1.43 and 1.35 Å. Both the full OptTS and its
retry slid to the separated products, ending with one −32 cm⁻¹ mode. The old
end's guess (N–H 1.49 Å) reached R7's saddle. A single straight line through
the donor–H, H···acceptor plane misses some saddles whichever end it takes.
Driving H···acceptor alone was rejected in ADR 0065.

In the gold-standard trees, 4,070 of 5,528 grids have a hydrogen axis. Of the
3,752 whose donor end differs from the start's H···acceptor distance and that
had a guess to try, 165 reached their own Candidate's reaction, 2,860 another
reaction, and 727 no saddle that changes a bond.

## Decision

- After the IRC phase and the no-change rounds (ADR 0068), a grid qualifies
  when it has a hydrogen axis whose donor end differs from the start's
  H···acceptor distance, its own first guess started OptTS, and it ends with
  no saddle that changes a bond. That means no pass, or a pass whose saddle
  (its own or the one it merged into) is missing or shows no change.
- A qualifying grid is scanned once more in `scans/<grid>/long-donor/`, with
  each donor end at the start's H···acceptor distance. The layout is the
  grid's own, with its own `grid.json`, outer scan and rows. Its guesses run
  as the grid's next attempts, its own last attempt stepping aside under
  `attempt-<n>/`. The merge, the IRC and the no-change rounds then run over
  what they pass.
- A grid whose saddle changes a bond, its own Candidate's reaction or
  another, is not rescanned. A saddle of another reaction is a real find, and
  rescanning those grids too would nearly double the cost of every hydrogen
  grid.
- The rescan is part of the grid's work, as a further guess is. `plan.json`
  and its consent are unchanged. The folder's presence marks the rescan, so a
  resumed run reads it back instead of scanning again.

## Consequences

Measured on scratch copies of two gold trees, each rerun at this revision:

- **BH₂NH₂ dimer** (R1–R7): 3 grids rescanned. R7 is found again, its own
  grid reaching the 310.5 kJ/mol saddle the old donor end found. Distinct
  element-level reactions went from 12 to 14, with none lost, for 1.2 more
  job-minutes on a 7.6-minute tree.
- **Butenol + water** (R47–R55): 29 grids rescanned. One more distinct
  reaction (55 to 56), none lost, for 22.5 more job-minutes on 109. R55 stays
  missed: its grid's second guess reached another reaction, so the grid does
  not qualify, and none of its three guesses reaches R55.
- `--status`'s grid counts and the funnel read each grid's own `grid.json`,
  not the rescan's points.
