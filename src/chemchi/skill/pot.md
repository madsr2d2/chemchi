# Exploring a reaction with `chemchi pot`

## Contents

- Rules
- One step
- The consent points
- Unattended
- Reading a step
- The outer loop
- Conditions, Target and preparation
- Routes

`chemchi pot` explores one molecule or two partners at GFN2-xTB. A **pot** holds `pot.json` (conditions, Target, state jobs, edges); its **steps** are subfolders holding `step.json` (`partners/`, Candidates, plan, reference, `pools/`, `grids/`). Saddles are fast starting points for DFT, not reliable barriers or a complete search.

## Rules

- **Ask for the core count first; never omit `--cores N`.** Ask before the first job if unstated; pass `--cores N` to every `pot ts` (and `--plan-only`), and keep beside-pot jobs (`chemchi run`, CREST, xtb) inside the same budget. Never use `nproc` or `lscpu`. In the same Turn 1 setup, you may also request standing consent for fast `--quick` CREST on small partners (≤ 25 atoms); once confirmed, you may pass `--crest-ok` on `--plan-only` for partners ≤ 25 atoms, while always stopping at the conformer-search consent point for partners > 25 atoms or non-quick CREST, and always stopping at the plan's counts before `pot ts`.
- **At most one `pot ts` at a time.** Each uses the full `--cores N` budget (on hybrid CPUs, keep `N` within fast P-cores or their SMT threads).
- **One step per turn; no tier starts unapproved.** The agent proposes structures, bounds, Search region and solvent through the ask-user widget with a recommendation, and the person confirms or changes them (`## Unattended` is non-interactive only). After a step finishes, report `chemchi pot status FOLDER` and `chemchi pot frontier POT` and end your turn for the person's yes before branching.
- **Offer `pot prune` on a `prune:` line.** After a finished step or at the end, offer `chemchi pot prune FOLDER` (or `chemchi pot prune POT`), quoting the `frees` size from `pot status`; never prune unasked (pruning is final).
- Read a step with `chemchi pot status FOLDER` (`--json` for all keys) and `chemchi pot species FOLDER`, never raw files; do not walk `--help`.
- Run `pot ts` (even `--plan-only`) in the background and report when it exits.
- **Target not reached → inspect `chemchi pot frontier POT --sort target` and offer the next xtb step before proposing DFT.** Name `ts-multilevel.md` and `barrier.md` for DFT; start none unasked.

## One step

Run step commands from inside the step folder (`FOLDER` is `.`). **One molecule** (rearrangement, elimination, ring opening, shift, dissociation):
```sh sequence
chemchi pot init POT --solvent NAME
mkdir -p POT/STEP/partners && cd POT/STEP
chemchi new --smiles 'SMILES' --no-focus --draft partners/A
chemchi pot propose partners/A --enumerate --atoms ...
chemchi pot ts FOLDER --plan-only
chemchi pot ts FOLDER
chemchi pot status FOLDER
```
**Two partners**:
```sh sequence
chemchi pot init POT --solvent NAME
mkdir -p POT/STEP/partners && cd POT/STEP
chemchi new --smiles 'SMILES_A' --no-focus --draft partners/PARTNER_A
chemchi new --smiles 'SMILES_B' --no-focus --draft partners/PARTNER_B
chemchi pot propose partners/PARTNER_A partners/PARTNER_B --enumerate --atoms ...
chemchi pot ts FOLDER --plan-only
chemchi pot ts FOLDER
chemchi pot status FOLDER
```
Show drafts with `chemchi focus partners/PARTNER_A --beside partners/PARTNER_B` (one molecule: `chemchi focus partners/A`). Write each SMILES with the conditions' protonation, tautomer and stereochemistry; never write coordinates. Pick reacting sites from `chemchi describe partners/PARTNER` (H site's `on` atom; ring-opening `region_atoms`). `--atoms a3 b5` (partner letter, 0-based atom) sets the Search region (optional on small molecules); an empty region exits 0 and names widening atoms.

`pot propose` bounds: `--max-form` (default 3, at most 2 heavy-heavy; a given value lifts that; 0 allowed for one molecule), `--max-break` (3), `--max-changes` (5). `--product 'PRODUCT_SMILES'` filters to that product; `--mapped REACTION` sets one Candidate. Re-running `pot propose` with a new set drops the plan. `--enumerate` prints the top ten Candidates (`c1 forms ... -> ...`); read that table rather than parsing `step.json`.

`pot ts` plans when no plan exists or a planning flag is given (building the **Start pool** and Coordinate grids), then runs them; `--plan-only` stops after planning. Planning flags: `--solvent NAME` (default pot's), `--starts N` (default 2; 3 for one molecule), `--ceiling KJ` (150), `--crest-ok A|B|all`, `--refresh-crest A|B|all`, `--crest-floor N`, `--pool DIR` (`B=DIR`), `--every-candidate`, `--cores N`; search flags: `--irc kick|orca` (default `kick`), `--no-irc`, `--no-early-stop`. Resuming skips finished work; a failed IRC retries on the next `pot ts`. A single-step pot defaults to it (`chemchi pot ts POT`).

## The consent points

1. **Bounds, Search region and solvent** (no default solvent: ALPB name or `none`), before `pot propose` and planning.
2. **Conformer search**, when `pot ts` stops for it (or pre-approved in Turn 1 for fast `--quick` CREST on partners ≤ 25 atoms): name each flexible partner, atom count, GFN2 on GFN-FF quick mode and solvent; warn large searches take hours. Always stop here for partners > 25 atoms or non-quick CREST. Acceptance is `--crest-ok A` (`B`, `all`), asked once.
3. **The plan's counts**, after `pot ts --plan-only`: starts (and strained ones), Coordinate grids, worst-case points and new grids, plus pool conformers/energies and `ceiling:` reference energy; read those lines, not `step.json`.

## Unattended

**Non-interactive scripts/harnesses only (no human present).** Never copy `--crest-ok all` unapproved into an interactive session; without standing consent for small partners (≤ 25 atoms), always stop at the conformer-search consent point when a person is present. With no person present, the caller supplies solvent and Search region, `--crest-ok all` accepts searches, and nothing asks:
```sh sequence
chemchi pot init POT --solvent NAME
mkdir -p POT/STEP/partners && cd POT/STEP
chemchi new --smiles 'SMILES' --no-focus --draft partners/A
chemchi pot propose partners/A --enumerate --atoms ...
chemchi pot ts FOLDER --crest-ok all
chemchi pot status FOLDER
```
Report the plan's `consent:` line and verified saddles only. A changed solvent or older-schema plan needs a fresh step folder.

## Reading a step

`chemchi pot status FOLDER` (or `chemchi pot status POT STEP`) prints plan, pool, a 1-line grid summary, funnel (`Candidates → coordinates → grids → guesses under the ceiling → OptTS → IRC saddles → verified`), and Candidate findings (`--grids` per-grid detail, `--all` all rows and grids, `--json` all keys). `chemchi pot species FOLDER` lists verified species and edges. Heights are E(TS) − E(separated partners) with intrinsic barriers beside them; saddles are numbered `ts-00` up by height. A verified saddle has one imaginary mode and minimised IRC ends (imaginary-mode kick + `xtb --opt` by default, falling back to 10-step ORCA IRC; short ORCA IRC directions retry once with tight thresholds). `!` flags (`irc_not_converged`, `irc_short`, `ts_relaxed`) must be read before building on a TS.
A `prune:` line means finished steps can be pruned: offer `pot prune` quoting `frees`, and run only on the person's yes. Pruning keeps `ts-NN/` (without ORCA scratch), folds timings into `step.json`, and deletes grids (old paths still resolve); pruning is final.
Post-step free energies: run `chemchi pot thermo POT --cores N` (or `--step STEP`) to compute quasi-RRHO `ΔG‡(1 atm)` and solution `ΔG‡(1 M)` on the lowest verified saddle per unique reaction, cached in `step.json` across `pot prune`.

## The outer loop

`chemchi pot frontier POT` lists open reachable intermediates with barrier, `ΔE_kj`, spectators, motifs, `cyclize:` ring-closure pairs, `qm:` sites (top Fukui `elec`/`nuc` atoms, weakest Wiberg bonds, 0-based; needs xtb or a cache) and geometry (`--all`, `--ceiling N`, `--top N`; `--sort target` ranks by Target MCS/`Δformula` or motif atoms). When the best minimax barrier exceeds the 7-day Eyring threshold at the pot's `temperature_k`, it prints a `kinetics:` warning; when xtb is available, it also ranks untried `(stable frontier species, bulk reagent)` pairs under `pairings:` by intermolecular HOMO–LUMO gap and local softness.

**No-target / exploratory runs:** use `--enumerate` (not single-product guesses) so competing channels in a region are all tested; include `cyclize:` atoms when branching an intermediate, and check unimolecular channels of multifunctional substrates alongside bimolecular attacks. Inspect `kinetics:` and `pairings:` before stopping — a `kinetics:` warning means the direct path is too slow at `temperature_k`, so offer a follow-up from `pairings:` (or solvent-/reagent-assisted). Branch with `chemchi pot branch POT SP_ID STEP --partner A --strip-spectators` (or `chemchi new FILE --charge C --mult M --draft partners/A`), waiting for the person's yes before each branch. `chemchi pot status POT` lists every step, layer and prep edge.

## Conditions, Target and preparation

- `chemchi pot conditions POT --solvent water --medium basic --ph 9.0` records medium; `--reagent NAME[:ROLE]=SMILES` (`=@JOB`) adds a reagent; non-aqueous pH needs `--acid-ref`, `--base-ref`, `--ref-pka`.
- `chemchi pot target POT --smiles SMILES` (`--motif NAME`) stores the Target; `chemchi pot target POT` searches verified species.
- `chemchi pot check-prep POT JOB` ranks finished CREST `protonate`/`deprotonate` sites by exploratory `ΔG_prep(pH)` and `pKa` (not barriers).
- `chemchi pot add POT JOB` registers a state job and walks provenance (`--edge KIND --from SRC --to JOB --reason TEXT` for manual prep edges). Steps are found, never added.

## Routes

`chemchi pot route POT --to JOB` (or species id, with `--from SRC`) gives the minimax route. Reaction edges stay in one formula/charge/mult/method/solvent; prep edges carry `ΔG_prep(pH)` only. The pot owns `pot.json` and `refs/`.
