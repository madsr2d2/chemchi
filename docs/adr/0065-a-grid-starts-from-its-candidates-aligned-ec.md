# A grid starts from its Candidate's Aligned EC, and exploration does not dock

## Status

Accepted. Amended by ADR 0067: the donor–H distance ends at its broken
target, and a full OptTS recomputes its Hessian and retries once. Supersedes in part ADR 0023 for two partners: the docking's poses
are no longer the Start pool, and no shortlist maps a set onto a pose. Amends
ADR 0064: a grid belongs to one Candidate's start and is not shared, and a
Transferred hydrogen's axis moves both of its bonds. One-molecule runs keep
ADR 0027's conformer starts. Amended by ADR 0081: the Aligned ECs live under `starts/`.

## Context

The docking served two purposes. A favourable contact makes a good encounter
complex, and it was also used as the start of every Candidate's grid. For
most Candidates no docked pose had the reacting atoms lined up, and the grid
inherited the orientation of the least-bad pose. On the H₂O₂ +
1,3-diacetoxyacetone model system (GFN2, ALPB water, 412 Candidates), the
grid route from docked starts found 1–2 of the 4 reactions the old route
found under the ceiling. Which ones it found changed from one docking run to
the next.

The docking was never the barrier reference. `reference.json` for two
partners is the sum of each partner's lowest conformer energy. Once the scan
stops reading the docking, nothing else on the route does.

Built for each Candidate from the partners' conformers, aligned starts
recovered all 4 of those reactions, each from both of its starts. Building
824 starts took 3.5 minutes on 4 workers.

That set excluded the H₂O₂-shuttled enolisation, a double H transfer through
a six-membered ring, which neither kind of start found. Its aligned starts
already closed the ring. The failure was the axis. Driving only H···acceptor
pulled the donor carbon toward the acceptor with the H still bridging them,
and the surface climbed to a cliff. Moving the donor–H and H···acceptor
distances together gave smooth surfaces. The enolisation's saddle came from
one of its two starts, and the four single-H-transfer additions kept the same
saddles.

## Decision

- **Aligned EC.** For each Candidate and each of its `--starts` conformer
  pairs, partner B is placed as a rigid
  body against partner A. Each bond the set forms between the partners is
  placed at its covalent sum + 1.2 Å. No other contact between the partners
  may be under 2.8 Å between heavy atoms or 2.0 Å with a hydrogen. The fit is
  a random-restart search seeded from the set's signature and the two
  conformers, so a Candidate gets the same start whatever its rank. One xtb
  optimisation then holds those distances in the run's solvent. A fit whose
  cost is above 2.0 is marked strained and still runs. The first start takes
  the lowest summed-energy conformer pair, and each next the lowest pair whose
  conformers no earlier start has used. Every set has a
  forming pair between the partners, so every fit has a target.
- **Grids.** A grid is identified by its start and its ordered Drivers. It
  belongs to that start's Candidate, so no grid is shared. IRC attribution is
  unchanged.
- **Transferred hydrogen axis.** One axis moves H···acceptor from the start's
  distance to the H–Y covalent sum, and donor–H from the start's distance to
  the start's H···acceptor distance, as one concerted xtb scan.
- **A guess margin.** OptTS starts for a TS guess up to the ceiling + 100
  kJ/mol, and a grid stops early 50 kJ/mol above that. On the model system a
  relaxed grid's guess lay 32–51 kJ/mol above the saddle OptTS reached from
  it, so a guess judged at the 150 kJ/mol ceiling hid c40 (saddle 136) and
  c161 (saddle 162): at the default ceiling the route found 1 of the 4
  reactions, with the margin 3. A saddle over the ceiling is listed with its
  barrier. The cost is OptTS on more guesses (322 against 62 there).
- **No docking in exploration.** A two-partner exploration does not dock and
  reads no pose. A supplied partner's conformers feed its Aligned ECs. The
  reference is unchanged. `chemchi dock` and its pool stay.

## Considered Options

- **Keep docked starts and widen the shortlist.** Rejected. More poses do not
  line up a reaction that no pose lines up, and the outcome would still
  follow the docking's randomness.
- **Keep the docking as a second reference** (the lowest encounter complex).
  Rejected. The IRC's local E(TS) − E(RC) already stands beside the headline,
  and the docking would cost run time without feeding the scan.
- **An alignment term that closes the ring for a double H transfer.**
  Rejected. The measured aligned starts already closed it.
- **A separate target distance for hydrogen pairs.** Not taken. The single
  value reached every measured single-H-transfer saddle.

## Consequences

`plan.json`'s grids name their start instead of a pose, and `PLAN_SCHEMA`
bumps. No released folder holds docked-pose grids, so the earlier schema has
no reader. Starts are per-Candidate records, named by the set's signature and
filtered by the kept set of the plan that now stands. `--status` reads each
grid's Candidate from its start and maps nothing onto poses. A start built
from a conformer that hides the reacting atom shows up as strained, and the
next conformer pair covers it.
