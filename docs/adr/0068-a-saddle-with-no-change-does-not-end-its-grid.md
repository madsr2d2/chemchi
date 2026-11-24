# A saddle whose IRC shows no change does not end its grid

## Status

Accepted. Amends ADR 0064: a grid tries its guesses in turn until a saddle
passes the gate and its IRC ends differ in a bond, not only until one passes
the gate. Amended by ADR 0070: a gas-phase saddle with an ion-pair end does not
end its grid either.

## Context

ADR 0064 lets a grid give up to three guesses, tried in turn until a saddle
passes the gate. The gate reads the full OptTS alone: one stiff imaginary mode
that moves the grid's changed atoms. A conformational saddle can pass it. On
TS-tools R55 the full OptTS from the first guess landed on a saddle 1.3 kJ/mol
above the partners (−156 cm⁻¹) whose mode moved the changed atoms. Its IRC ends
were one bond graph, the saddle read `no change`, and the grid stopped: its
other two guesses (327 and 370 kJ/mol) never ran, and R55, which the grid run
before the scan audit found, was lost.

Across the 11 gold-standard trees the scan audit left (the model system and
the TS-tools quick set at master 9b6d104), 216 of 1,366 verified saddles show
no change. 126 of them stand in grids that still had guesses under the ceiling
to try, 170 guesses in all. Only the IRC can tell a no-change saddle from a
reaction, so the gate cannot catch these earlier.

## Decision

- After the IRC phase, a grid whose pass reached a saddle with no change, its
  own or the one its pass merged into, and that still has a guess under the
  ceiling steps that attempt aside under `attempt-<n>/`, with its pass, its
  IRC and its saddle, and runs its next guess. The merge and the IRC then run
  again over what those attempts pass, until no grid with a guess left stands
  on such a saddle.
- A grid with no guess left keeps its no-change saddle, so `--status` and the
  saddles table still show it as `no change`.
- The route looks for chemistry that changes connectivity. "No change" is the
  IRC ends' bond graphs compared by atom index, so it covers a complex
  reorganising (R55's water moving between contacts on the butenol), a
  conformer change and a stereo-only change (E/Z, an inversion, an
  epimerisation) alike, and none of them ends a grid. Conformers are CREST's
  work, not the route's. A degenerate exchange changes bonds by index and
  counts as a change.
- `--no-irc` cannot tell a change, so a run without the IRC stops at the first
  pass as before.

## Consequences

- At most 170 more attempts over the gold trees, each two OptTS stages and,
  when it passes, an IRC. Against the 5,528 grids of those trees this is a few
  per cent of the TS tier.
- A grid whose later guesses all fail no longer shows the no-change saddle of
  its earlier attempt: its standing attempt is the latest, and its Candidate
  reads `gate failed`. The earlier saddle stays on disk under `attempt-<n>/`.
- A tree written before this change gets the extra attempts when its route
  runs again: the finished jobs are read back, and the round runs from them.
