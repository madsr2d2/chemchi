# Exploration efficiency: reactive-site scoping and coarse-to-fine 2D grids

## Status

Accepted (2026-11-27). Settled in a grilling on `explore --ts` wall-clock and
compute cost on moderate workstations (8–32 cores), grounded in measurements
from the H2O2 + 1,3-diacetoxyacetone model system.

## Context

`explore` (deterministic inner loop) paired with `campaign` (human/agent outer
loop) avoids multi-generation combinatorial blow-up, but each single generation
still spends most of its xtb budget in two places:

1. **Unscoped Candidate enumeration**: without `--atoms`, `propose --enumerate`
   enumerates bond changes across every atom, including unactivated alkyl/aryl
   `no_role` atoms that generate dead-end C–H activation Candidates.
2. **Uniform `0.15 Å` 2D coordinate grids**: a 2D grid runs O(N²) constrained
   xtb optimizations even across flat or uphill regions far from the saddle
   ridge.

We also measured whether a driver-mode imaginary-frequency projection gate
before IRC would save work on the model system (`H2O2-bridge-wide` and
`ketone-anion-unimolecular`):
- `H2O2-bridge-wide`: 134 verified saddles — **112 (84%) serendipitous drift**,
  19 (14%) planned, **3 (2%) conformational (`no_bond_change`)**.
- `ketone-anion-unimolecular`: 77 verified saddles — **60 (78%) serendipitous
  drift**, 13 (17%) planned, **4 (5%) conformational (`no_bond_change`)**.

Serendipitous drift is a primary discovery asset of `explore`, while
conformational IRCs are only 2–5%.

## Decision

- **Recall-neutral benchmark floor**: every efficiency change is verified
  against the 59-reaction TS-tools benchmark (`docs/skill-evals/benchmark/`).
  Speedups never trade away recall.
- **Ticket A — Audit `describe` roles & default `no_role` Search region**:
  1. Audit `build/reactivity.py` against all 59 benchmark reactions to identify
     any general chemical role currently falling into `no_role`, and harden
     the role table where general chemistry is missing (never reaction-specific
     hacks).
  2. Default `propose --enumerate` (when neither `--atoms` nor `--all-atoms`
     is given) to exclude **only `no_role` atoms**, keeping all 6 reactive
     roles (including `weak nucleophile` such as neutral alcohol O). Always
     fall back to all atoms if bond-order perception fails or yields no role
     atoms, and print the scoped region explicitly.
  3. Add `--all-atoms` to widen back out to the full molecule.
- **Ticket B — Two-pass coarse-to-fine 2D coordinate grids**:
  1. 1D grids and short axes (`<= 4` points at `0.15 Å`) stay at `0.15 Å`.
  2. 2D grids run Pass 1 at `0.30 Å` (2× `GRID_STEP`) with existing
     `E_STOP_MARGIN` row-pruning active so dead/uphill grids abort ~4× faster.
  3. If Pass 1 yields viable bottleneck peak(s) within `ceiling + GUESS_MARGIN`,
     Pass 2 refines at `0.15 Å` only inside the `±0.30 Å` (±1 coarse cell)
     neighborhood around the top coarse peak(s) (up to `GUESSES_PER_GRID`).
  4. `grid.json` records both passes cleanly so resume and `--status` remain
     transparent.
- **Declined: driver-mode projection gate before IRC**: rejected based on the
  78–84% drift vs. 2–5% conformational measurement above.
- **Folder-local provenance preserved**: `explore` stays strictly folder-local
  (no cross-folder `scans/` coupling).

## Consequences

- Candidate counts shrink before any xtb job is planned, multiplying every
  downstream speedup.
- 2D grid xtb point counts drop ~3–4× while preserving `0.15 Å` guess
  resolution at the saddle ridge.
- Serendipitous drift discovery is fully preserved.
- Deferred efficiency candidates (1D-before-2D / per-worker xtb thread
  scheduling, cross-folder `(start, drivers)` reuse if profiling warrants it,
  and OptTS product-side retry) are recorded as "Where to go next" on Ticket B
  for after these two wins are measured.
