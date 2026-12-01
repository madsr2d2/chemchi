# `pot`: unified exploration & campaign outer loop, conditions, frontier steering, and isodesmic prep thermodynamics

## Status

Accepted (2026-11-28). Settled in a grilling on #595 and outer-loop agent steering.

Amended by ADR 0083: the manifest is `pot.json`, and a pot finds its steps
by `step.json` instead of registering them.

## Context

`explore` (single-generation deterministic PES search) and `campaign` (multi-generation layered species graph, Target search, and minimax routing) currently have two separate problems:

1. **Fragmented namespace**: a single-generation `explore` run is just a 1-step campaign, yet the two tools live under separate top-level commands (`explore` and `campaign`) with mismatched metaphors that do not carry `chemchi`'s playful, chemistry-native vocabulary.
2. **Missing outer-loop decision context for the agent**: after a generation finishes, the agent sees `explore --species` (raw Hartree energies, no relative `ΔE`, no indication of what has already been branched) and `campaign status` / `target`. It has:
   - no durable record of the **reaction conditions** (solvent, medium/pH, temperature, available reagents/catalysts) in the manifest,
   - no **frontier view** of open, reachable intermediates across layers with kinetic + thermodynamic stability, spectator flags, `describe` activation hints, and Target-guided proximity,
   - no quantitative **protonation / deprotonation thermodynamics** to distinguish an accessible proton transfer (e.g. `-OOH` at pH 9) from an impossible one (e.g. aliphatic `C–H`), because prep edges carry raw `Eh -> Eh` energies with no reference pair.

Meanwhile, #595 also listed post-discovery quantitative capabilities (route-level DFT refinement and conformer/ΔG node anchoring). You need the right mechanism at xtb before spending DFT hours refining it, so we split #595 into two sequential waves:
- **Wave 1 (this ADR)**: unified `chemchi pot` + `[conditions]` + `pot frontier` + on-the-fly isodesmic pH/pKa prep thermodynamics.
- **Wave 2 (separate follow-up issue)**: route-level DFT refinement (`pot refine`) and conformer/ΔG node anchoring.

## Decision

### 1. Unified namespace: `chemchi pot`

- Introduce **`chemchi pot`** ("one-pot reaction") as the unified front door for both single-generation exploration (a 1-step pot) and multi-generation mechanism search:
  - `pot init`, `pot conditions`, `pot target`, `pot add`, `pot status`, `pot frontier`, `pot check-prep`, `pot route` manage the pot.
  - `pot plan`, `pot ts`, `pot species` operate on a step folder inside the pot and automatically register it in `pot.toml` (defaulting to the pot's only/current step when unambiguous).
- Manifest file: **`pot.toml`** in the pot directory. Existing `campaign.toml` files are read transparently for backwards compatibility.
- **Backwards-compatible aliases**: `chemchi explore` and `chemchi campaign` remain working thin aliases so existing scripts, folders, and tests keep working while the agent skills migrate to `pot.md`.

### 2. Reaction environment: `[conditions]` in `pot.toml`

- Add an optional `[conditions]` section (configurable via `pot init` / `pot conditions`):
  - `solvent`, `temperature_k` (default `298.15`),
  - `medium` (`acidic` | `neutral` | `basic`) and optional `ph`,
  - `reagents`: named species present in the pot (SMILES or job path, plus optional role tag such as `substrate`, `reagent`, `catalyst`, `acid`, `base`, `solvent`),
  - optional custom acid/base reference pair (`acid_ref`, `base_ref`, `ref_pka`) for isodesmic proton-transfer thermodynamics.
- Existing manifests without `[conditions]` remain 100% valid.

### 3. On-the-fly isodesmic pH / pKa thermodynamics

- To score protonation/deprotonation without inventing a naked proton energy, use the balanced **isodesmic reaction** at the same method and solvent against a conjugate reference pair $(\text{HRef}, \text{Ref}^-)$ with known $\mathrm{p}K_a(\text{HRef})$:
  $$\Delta E_{\text{iso}} = \big(E(\text{A}^-) + E(\text{HRef})\big) - \big(E(\text{AH}) + E(\text{Ref}^-)\big)$$
  $$\Delta G_{\text{deprot}}(\text{pH}) \approx \Delta E_{\text{iso}} + RT \ln 10 \cdot \big(\mathrm{p}K_a(\text{HRef}) - \text{pH}\big)$$
  (and the negative for protonation $\text{B} \to \text{BH}^+$).
- **Auto-compute & cache on the fly**: when a pH/prep calculation needs reference energies that were not supplied as finished job directories, `chemchi` runs a fast GFN2-xTB optimization (~1 s total) on the two small reference molecules and caches them under `<pot>/refs/<method>-<solvent>/`.
- **Charge-matched built-in aqueous defaults** (when `solvent = water` and `ph` is set, with no custom reference override):
  - `0 → −1` deprotonation: **`AcOH / AcO⁻`** (`CC(=O)O` / `CC(=O)[O-]`, $\mathrm{p}K_a = 4.76$) — better behaved in continuum solvation (ALPB) than bare `OH⁻`.
  - `0 → +1` protonation: **`NH₄⁺ / NH₃`** (`[NH4+]` / `N`, $\mathrm{p}K_a = 9.25$) — better behaved than bare `H₃O⁺`.
  - Non-aqueous solvents require an explicit `--acid-ref` / `--base-ref` / `--ref-pka` pair (never silently reusing aqueous pKa values).
- **Pre-branch scoring (`pot check-prep`)**: reads existing energies from a finished CREST `deprotonate` / `protonate` ensemble plus the cached reference pair to rank every protomer/deprotomer site by exploratory $\Delta G_{\text{prep}}(\text{pH})$ (zero new xtb runs on the candidate ensemble).
- **Honest reporting on `pot route`**: when a reference pair + pH is active, `pot route` displays the isodesmic $\Delta G_{\text{prep}}(\text{pH})$ as an **explicit annotation on the `prep` edge** (labelled `exploratory xtb isodesmic, not a barrier`) while keeping per-layer minimax TS barrier heights separate.

### 4. Target-steered `pot frontier`

- `pot frontier` summarizes the pot's **open, reachable intermediates** across all explore layers (excluding species already branched into a child step or prep edge, matching both whole species and stripped main fragments when spectators like `H2O` are present; `--all` shows branched and unreached species too).
- Every row surfaces:
  1. **Kinetics**: minimax barrier height (`height_kj`),
  2. **Thermodynamics**: relative stability (`ΔE_kj` vs layer start),
  3. **Compact chemical hints** (by default): spectator fragments present (matching `[conditions].reagents` / solvent) and `describe` activation flags (e.g. `weak-nuc (needs deprot)` in basic medium),
  4. **Target proximity** (when a Target is stored; amended below):
     - **SMILES Target**: heavy-atom/bond MCS overlap (`e.g. 10/12 bonds`) + exact formula delta (`Δformula: +H2O`, `+H+`, etc.),
     - **Motif Target**: largest connected sub-pattern of the motif already present + its atom indices (ready to pass to `--atoms`).
- Sorting: `--sort barrier` default (never hiding low-barrier intermediates that rearrange later), with `--sort target` to bubble closest Target precursors to the top.

### 5. Consent model preserved

- Human approval remains required at every outer-loop branch (`pot.md`); there is no autonomous multi-generation loop in this wave.

## Consequences

- Single-generation and multi-generation exploration share one cohesive mental model (`chemchi pot`) without breaking existing `explore` / `campaign` workflows.
- The outer-loop agent gets a single, decision-ready view (`pot frontier` + `[conditions]` + `pot check-prep`) instead of eyeballing raw Hartree tables or guessing protonation states from chat history.
- Wave 2 (route-level DFT refinement and conformer/ΔG node anchoring) stays cleanly decoupled as a follow-up issue.

## Amended 2026-11-28: proximity whether or not the Target is reached

Target proximity is shown whenever a Target is stored. A one-molecule SMILES
Target is now also found as a fragment of a larger species, so a bimolecular
layer can reach it early through one costly route; the person still wants the
other open species ranked against it (the exact Target scoring 1.0, then a
fragment one dehydration away, then one an oxidation away). Whether the Target
is reached stays in the frontier's `target` block. SMILES proximity is read on
the species' best-matching fragment with a bond-order-exact MCS, and its
`Δformula` is that fragment's.

## Amended 2026-11-28: `pot` is the only exploration interface

The backwards-compatible aliases are gone. In role-played agent runs the
aliases kept their own skill files, and an agent that read `explore.md`
bypassed the pot entirely (no `pot.toml`, no conditions, no Target), while
one that used `pot` still loaded the 31 KB `explore.md` it pointed to. So:

- `chemchi explore`, `chemchi campaign` and the top-level `chemchi propose`
  are no longer commands; each word is refused naming the `pot` action that
  does its work. `propose` moved to `chemchi pot propose`, which registers a
  step whose Candidates it writes inside a pot in that pot's manifest.
- A step's per-Candidate status is `chemchi pot status POT STEP` (or `pot
  status REACTION_FOLDER`), with `--all`; `pot status POT` stays the pot-level
  view. `pot plan`, `pot ts`, `pot species` and a step's `status` take a
  Reaction folder directly, and a step inside a pot registers in it.
- The skill's exploration guide is one self-contained `pot.md`; `explore.md`
  and `campaign.md` are deleted. It states the outer-loop rule: a Target not
  reached sends the agent to `pot frontier --sort target` for the next xtb
  step before any DFT is proposed.
- The core modules (`explore_*`, `campaign_*`) stay as `pot`'s
  implementation, and `campaign.toml` is still read.
