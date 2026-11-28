# Reaction pots: unified single-step and multi-step mechanism exploration

## Contents

- Initialize the pot and set `[conditions]`
- Store the Target (when known)
- Run single-step explorations inside the pot
- Steer the outer loop with `pot frontier`
- Check protonation / deprotonation thermodynamics with `pot check-prep`
- Query routes with `pot route`

`chemchi pot` is the unified front door for both a single-generation
exploration (a one-step pot) and a multi-generation mechanism search. It keeps
one manifest (`pot.toml`; reading an existing `campaign.toml` transparently)
holding optional reaction `[conditions]`, an optional Target, read-only member
folders, and typed preparation edges. `chemchi explore` and `chemchi campaign`
remain thin backwards-compatible aliases; see `explore.md` for the inner-loop
plan/grid/saddle mechanics and `campaign.md` for the legacy alias commands.

Your role beside the person is the outer-loop strategist: record the reaction
conditions and Target up front, let each step's exploration stay deterministic,
use `pot frontier` and `pot check-prep` to choose only chemically productive
branches, and **wait for the person's explicit yes at every branch** (there is
no autonomous outer loop).

## 1. Initialize the pot and set `[conditions]`

Initialize once with `chemchi pot init DIR --name NAME`, optionally setting
reaction conditions immediately, or view and update them later with
`chemchi pot conditions DIR`:

- `chemchi pot conditions DIR --solvent water --medium basic --ph 9.0 --temperature 298.15`
- Add named reagents or spectators present in the pot with
  `--reagent SPEC` (`NAME[:ROLE]=SMILES` or `NAME[:ROLE]=@JOB`, repeatable;
  roles such as `substrate`, `reagent`, `catalyst`, `acid`, `base`, `solvent`).
- For non-aqueous solvents or gas phase, declare an explicit conjugate
  reference pair with `--acid-ref`, `--base-ref` and `--ref-pka` before
  scoring proton transfers (aqueous `solvent = water` automatically uses the
  charge-matched built-in defaults: `AcOH / AcO-` at `pKa 4.76` for
  deprotonation and `NH4+ / NH3` at `pKa 9.25` for protonation).
- `chemchi pot status DIR` surfaces `[conditions]`, the stored Target, every
  registered member, layer grouping, preparation edges, and any method/solvent
  mismatch.

## 2. Store the Target (when known)

If the person names what chemistry they are looking for, record it once in
`pot.toml`:

- Motif Target: `chemchi pot target DIR --motif NAME` (a `describe` catalogue
  name or raw SMARTS).
- Exact species Target: `chemchi pot target DIR --smiles SMILES` (with
  optional `--mult M`).
- Re-query after each step with `chemchi pot target DIR` to search every
  verified species across all explore layers (IRC ends of verified saddles
  only; never unverified scan endpoints or conformer pools).

## 3. Run single-step explorations inside the pot

After enumerating a Reaction folder (see `explore.md` for partner setup,
enumeration, and the three inner-loop consent points), run each tier through
the pot so the step is auto-registered in `pot.toml`:

- `chemchi pot plan DIR FOLDER` (inherits `[conditions].solvent` on the first
  plan when `--solvent` is omitted).
- `chemchi pot ts DIR FOLDER`
- `chemchi pot species DIR FOLDER`

When the pot has only one registered explore step (or was initialized directly
inside a Reaction folder), `FOLDER` may be omitted and `chemchi pot plan DIR`,
`chemchi pot ts DIR`, and `chemchi pot species DIR` default to that step
unambiguously. Existing folders or CREST state jobs can also be registered
directly with `chemchi pot add DIR FOLDER` (which walks provenance to pull
ancestors and infer preparation edges automatically; pass `--no-walk` to skip
walking, or `--edge supplied --from SRC --to JOB --reason TEXT` for an
explicit link).

## 4. Steer the outer loop with `pot frontier`

After a step finishes, run `chemchi pot frontier DIR` instead of eyeballing
raw Hartree tables or walking `scans/`:

- By default it lists only **open, reachable verified intermediates** across
  all explore layers, excluding species already branched via a preparation
  edge or child explore step (matching both whole species and spectator-stripped
  main fragments). Pass `--all` to reveal branched and unreached species,
  `--ceiling N` to filter by barrier, or `--top N` to cap rows.
- Every row shows both **kinetics** (minimax barrier `height_kj`) and
  **thermodynamics** (`ΔE_kj` vs layer start), fragment breakdown, spectator
  flags matching `[conditions].reagents` / `solvent`, compact `describe`
  activation hints (such as `weak-nuc (needs deprot)` in basic medium), and
  the best `.xyz` geometry path.
- When a Target is stored and not yet reached, run
  `chemchi pot frontier DIR --sort target` to bubble the closest precursors to
  the top:
  - **SMILES Target**: heavy-atom/bond MCS overlap and exact `Δformula`.
  - **Motif Target**: largest connected sub-pattern present and its 0-based
    atom indices, ready to pass to `propose --atoms`.

## 5. Check protonation / deprotonation thermodynamics with `pot check-prep`

Before branching from a finished CREST `deprotonate` or `protonate` job, score
all candidate sites at the pot's pH with `chemchi pot check-prep DIR JOB`:

- Reads the existing energies in `deprotonated.xyz` or `protonated.xyz` plus
  the conjugate reference pair cached under `<pot>/refs/<method>-<solvent>/`
  (zero new xtb runs on the candidate ensemble; the two small reference
  species are optimized once on the fly if not already cached or supplied).
- Ranks every protomer/deprotomer site cheapest-first by exploratory
  `ΔG_prep(pH)` and estimated `pKa`, with 1-based point indices ready for
  `chemchi derive JOB --point N --draft DIR`.
- Always report these numbers honestly as **exploratory xtb isodesmic
  estimates, not barriers**, and wait for the person's approval before
  drafting and running the next generation.

## 6. Query routes with `pot route`

Once a Target species is reached (or to inspect any verified intermediate),
run `chemchi pot route DIR --to JOB` (or pass a species id printed by
`pot target` / `pot frontier`, with optional `--from SRC`):

- Reaction edges stay strictly inside one `(formula, charge, mult, method,
  solvent)` layer; `pot route` never mixes levels or solvents on one scale.
- Preparation edges (`protonate`, `deprotonate`, `tautomerize`, `add_partner`,
  `drop_fragment`, `supplied`) never carry a TS barrier. When `[conditions].ph`
  and a valid reference pair are active, `protonate` and `deprotonate` edges
  carry an explicit exploratory `ΔG_prep(pH)` annotation (`exploratory xtb
  isodesmic, not a barrier`) while per-layer minimax TS barriers stay separate.
- **Members are strictly read-only.** The pot owns only `pot.toml` and its
  reference cache under `refs/`; it never modifies a member folder.
