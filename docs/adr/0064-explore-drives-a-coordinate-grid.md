# Exploration drives a Coordinate grid, not a product screen or named scans

_Amended by ADR 0065: a grid belongs to one start, and a Transferred hydrogen's axis moves both its bonds. Amended by ADR 0068: a saddle whose IRC shows no change does not end its grid._

## Status

Accepted. Supersedes in part ADRs 0020, 0024, 0031 and 0052: the product
screen is removed, and the one-bond, concerted, proton-transfer and nested
scan kinds are replaced by one Coordinate grid per pose and Driver list. Amended by ADR 0081: the grids live under `grids/`, each with one `grid.json` record.

## Context

The route spent its budget in the wrong places. On a host run the product
screen took about 17 of 43.7 job-hours to choose 28 of 414 Candidates, and
85% of the reactions it found were not the set's own reaction. Its scans drove
the wrong coordinates: one-bond scans of every changed bond, a linear scan over
all of them, three holds for a transferred proton and a nested fallback. On a
measured benzyl alcohol + dioxirane O insertion (GFN2, gas phase), the saddle
sits at C···O 2.43 Å; two of the three proton holds gave no TS guess, and the
third reached the saddle only after 159 OptTS cycles.

A 36 × 32 constrained-optimisation grid over the forming C···O distance and
the transferred H···O distance found the saddle in about a minute on 8 cores.
Its bottleneck point was a good OptTS start at every density tried: 36 × 32
reached it in 9 cycles, 12 × 11 in 19, and 6 × 6 in 89. A 4 × 4 grid did not
converge in 300. The surface has cliffs, because the ring opens between
neighbouring rows; the last low point before the cliff was the useful start.
The grid's barrier estimate was 93 kJ/mol against the saddle's 94.

## Decision

- **Drivers.** A Candidate's changed bonds are classified from its graph. A
  Transferred hydrogen is an H in both a broken and a formed bond, and its
  formed bond is a Driver. Every formed heavy-atom bond is a Driver. Every
  other change is a Consequence, which is never driven and relaxes freely.
  With more than two Drivers the two with the largest pose-to-target change
  are kept, and the rest are Consequences for that grid. With no formed bond
  the broken heavy-atom bonds with the largest change are the Drivers, driven
  to 1.6 × the covalent sum.
- **Coordinate grid.** The approach axis runs from the pose's distance to the
  covalent sum + 0.3 Å; a Transferred hydrogen's axis runs from the pose's
  H···acceptor distance to its covalent sum. The step is 0.15 Å on both axes
  and for one- and two-dimensional grids. A grid is built from one outer 1D
  xtb `$scan` and one inner 1D `$scan` per outer row, started from that row's
  outer frame; rows run in parallel across the workers. A pose and ordered
  Driver list is one grid, shared by every Candidate with those Drivers, and
  it answers to the first Candidate in rank order that planned it.
- **Guess.** The TS guess is the highest point on the minimax (bottleneck)
  path over the grid's 4-neighbour graph from the pose to the product region,
  the points where every Driver is formed. A Driver counts as formed at its
  axis end or within the one-bond rule's limit. A grid with no such path, or
  whose highest point is the pose, gives no guess (`no peak`). A grid gives
  up to three guesses, tried in turn until a saddle passes the gate: after a
  failed attempt the next guess is the highest point of the path with every
  earlier guess and its neighbours blocked. The two OptTS stages and the IRC
  attribution are unchanged; a failed TS-active stage retries once from the
  next point along the path on the product side.
- **Barrier ceiling and early stop.** `--ceiling` now judges a guess's barrier
  against `reference.json`, with a default of 150 kJ/mol. A guess above it
  starts no OptTS and is listed. `E_stop` is the ceiling + 50 kJ/mol (ADR 0065
  adds a guess margin of 100 kJ/mol to both); a grid
  stops once every point of a finished row is above it, or when the outer
  scan passes it. A row is never cut short, and rows not run are recorded as
  not computed and treated as above `E_stop` by the path. Raising the ceiling
  resumes the not-computed rows; lowering it deletes nothing.
- **No product screen.** Product geometries and energies come from the IRC
  ends. The ceiling and the early stop remove reactions whose barrier is too
  high; a set whose products are the partners is not enumerated.

## Considered Options

- **Cap the number of grids.** Rejected. A rank-order cap would bring the
  screen back in another form and decide coverage before the barrier does.
- **One xtb run per point.** Rejected. A grid would start about 130 processes
  instead of about 13, and chemchi would have to handle the step-to-step
  geometry itself; that was never measured.
- **ORCA's two-dimensional `%geom Scan`.** Rejected. It cannot stop early, and
  it adds ORCA's start-up cost to every grid.
- **A third axis.** Out of scope. The measured set's Candidates had at most
  two Drivers.
- **A rule-based filter for unlikely products.** Rejected. It would be a
  hand-written list of chemistry and would lose real reactions; the energies
  and the early stop decide instead.

## Consequences

`plan.json` is schema 7 with `grids` and a worst-case point count; the request
is schema 3 and no longer records `charged_concerted`; status schema 8 reports
grids, their computed and not-computed points and the new funnel. Old folders
keep their finished scans and saddles readable, but no old scan kind runs.
