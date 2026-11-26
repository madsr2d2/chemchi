# Priority-ordered Driver sets and adaptive early stopping

## Status

Accepted.

## Context

Deduplicating a plan to one Candidate per distinct Driver set (ADR 0071) cuts
TS-tools grids to 35% and the model system to 75%, confirmed live on all 11
`cf03ff7` trees and two held-out systems (#582). Trying to cut further with a
fixed 25% grid budget or LLM pair selection (#580, #583) either dropped real
low-barrier pathways or failed to beat deterministic heuristics.

Reframing pruning as **barrier-priority ordering** paired with **adaptive early
stopping** separates two cases cleanly: barren or high-barrier trees exit right
after a small floor, while rich trees keep resetting patience until discoveries
genuinely dry up.

Evaluated across 17 systems (the 10 TS-tools trees and model system of
`cf03ff7`, plus 6 held-out systems: two unimolecular, three larger TS-tools
pairs, and a 26-atom sterically hindered diketone in water), a three-term
equal-weight Step 1 score plus a Step 2 encounter-complex steric hinge ran
2,553 of 5,482 Driver-set grids (47%) while keeping 81 of 83 low first steps
under 150 kJ/mol (98%, including 40/40 on the 6 held-out systems) and 32 of 32
competitive basins within 60 kJ/mol of each tree's lowest barrier.

## Decision

- `explore --plan` (unless `--every-candidate` is given) orders `plan.json`'s
  `grids` by descending Driver-set priority score, keeping all starts of each
  Driver set grouped together:
  - Step 1 averages three equal-weight percentile ranks across the plan's
    Driver sets: cheapest broken-bond preparation cost (distinguishing
    multiple-bond reduction, strained 3- and 4-membered rings and weak
    heteroatom bonds from unstrained C–C sigma cleavage), whether any Candidate
    sharing the Driver set yields all neutral closed-shell products, and the
    fraction of Drivers whose perceived site roles match (`build.structure.reactivity`).
  - Step 2 subtracts a soft steric-clash hinge for two-partner Driver sets
    whose minimum Aligned EC energy exceeds 25 kJ/mol above `reference.json`
    (`min(0.8, 0.01 * max(0, dE - 25))`) plus `0.25` when every start is
    marked strained.
  - This requires no additional quantum calculations beyond the single GFN2
    single point and Aligned ECs `--plan` already runs.
- `explore --ts` runs Driver sets in parallel waves (at least 8 sets per wave)
  when more than 20 Driver sets are planned, IRC verification is active, and a
  ceiling is set. After running at least `max(10, ceil(20% * N))` Driver sets,
  it stops once `max(20, ceil(20% * N))` consecutive Driver sets yield no new
  verified first-step basin below the ceiling.
- `--no-early-stop` on `explore --ts` disables adaptive early stopping and runs
  every planned grid. Because unrun grids remain cleanly untouched in
  `plan.json`, any early-stopped run resumes from where it left off with
  `explore FOLDER --ts --no-early-stop`.

## Consequences

- Roughly halves grid work again on top of ADR 0071 (~10% of exhaustive gold
  grids on TS-tools, ~38% on the model system, ~54% of Driver sets on rich
  held-out systems) while preserving 100% of competitive low-barrier pathways
  across all 17 measured systems.
- Small plans (`<= 20` Driver sets), `--no-irc`, and mapped/ceiling-free runs
  still execute all planned grids in one pass.
- No schema change to `plan.json` or `candidates.json`.
