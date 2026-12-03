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

`chemchi pot` is the one exploration interface, from one molecule or two
partners at GFN2-xTB. A **pot** is a folder holding `pot.json`: the reaction
conditions, an optional Target, state jobs and edges; its **steps** are the
folders under it holding a `step.json`. A step is a Reaction
folder: `partners/`, one `step.json` holding the ranked Candidates
(Bond-change sets), the plan and the reference, `pools/` and `grids/`. Its
saddles are fast, steerable starting points for DFT, not reliable barriers
and not a complete search; a reaction not found is not ruled out.

## Rules

- **Ask for the core count first, and never omit `--cores N`.** If the person
  has not stated a core count, ask before starting the first job; pass
  `--cores N` to every `pot ts` (including `--plan-only`) and keep any jobs
  launched beside the pot (`chemchi run`, CREST, direct xtb) within the same
  budget. Never replace the person's count with `nproc` or `lscpu`.
- **Run at most one `pot ts` at a time.** Each `pot ts` uses the full
  `--cores N` budget; never launch concurrent `pot ts` processes.
- **One step per turn, and no tier starts unapproved.** Propose structures,
  bounds, Search region and solvent through the ask-user widget with a
  recommendation, and wait for confirmation (`## Unattended` applies only to
  non-interactive scripts with no human present). After a step finishes, report
  `chemchi pot status FOLDER` and `chemchi pot frontier POT` and end your turn
  to get the person's yes before branching.
- **Offer `pot prune` when `pot status` prints a `prune:` line.** At the end of
  a finished step or at the end of the investigation, offer
  `chemchi pot prune FOLDER` (or `chemchi pot prune POT` for all finished steps)
  and quote the `frees` size from `pot status` — never prune unasked, because a
  pruned step is final.
- Read a step with `chemchi pot status FOLDER` (`--json` for every key)
  and `chemchi pot species FOLDER`, never by printing the folder's files. The
  flags below are the ones a step needs; do not walk `--help` for them.
- `pot ts`, with or without `--plan-only`, takes minutes to hours: run it in
  the background, where the shell wakes you when it exits, and report then.
- **Target not reached → inspect `chemchi pot frontier POT --sort target` and
  offer the next xtb step before proposing DFT.** Every height is a starting
  point; name `ts-multilevel.md` and `barrier.md` as the DFT routes, and start
  none unless asked.

## One step

Run every step command from inside the step folder, where `FOLDER` is `.`;
the pot above it finds the step. **One molecule** (a
rearrangement, elimination, ring opening, shift or dissociation):
```sh sequence
chemchi pot init POT --solvent NAME
mkdir -p POT/STEP/partners && cd POT/STEP
chemchi new --smiles 'SMILES' --no-focus --draft partners/A
chemchi pot propose partners/A --enumerate --atoms ...
chemchi pot ts FOLDER --plan-only
chemchi pot ts FOLDER
chemchi pot status FOLDER
```
**Two partners**: the same, with both drafts and both partners proposed:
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
After the drafts, show them with `chemchi focus partners/PARTNER_A --beside
partners/PARTNER_B` (one molecule: `chemchi focus partners/A`). Write each
SMILES yourself with the protonation state, tautomer and stereochemistry the
conditions call for; never write coordinates. Choose the reacting sites from
`chemchi describe partners/PARTNER`: mark an H site's `on` atom, and a
ring-opening group's whole `region_atoms`. `--atoms a3 b5` (partner letter,
0-based atom) is the Search region; a small molecule needs none. A region
that admits nothing still exits 0 and names the atoms that would widen it.

`pot propose` bounds: `--max-form` (default 2), `--max-break` (default 3),
`--max-changes` (default 5); `--max-form 0` is allowed for one molecule. The default
3 already covers a one-step insertion: a dioxirane's O-insertion into a C–H
breaks 3 bonds. A known product narrows the step: `--product
'PRODUCT_SMILES'` (two partners) keeps only the Candidates that make it;
`--mapped REACTION` is the one Candidate. A wider region is a new `pot
propose`: a different Candidate set drops the plan, so the next `pot ts`
plans again. `--enumerate` prints the ten best-ranked
Candidates, one line each (`c1 forms a8(H)-b1(O) · breaks a0(O)-a8(H) -> ...`:
the bond changes, then each product's heavy-atom SMILES with its charge); read
that table rather than parsing `step.json`.

`pot ts` plans first when the folder holds no plan (none yet, or a
re-propose dropped it) or a planning flag is given: it builds the **Start pool** (one molecule: its conformers; two
partners: each Candidate's Aligned ECs) and plans each Candidate's
Coordinate grids, which drive its Drivers, then runs them. `--plan-only`
stops after the plan, which starts no ORCA job. The planning flags:
`--solvent NAME` (default the pot's), `--starts N` (default 2, or 3 for one
molecule), `--ceiling KJ` (150 kJ/mol unless given), `--crest-ok A|B|all`, `--refresh-crest A|B|all`, `--crest-floor N`,
`--pool DIR` (or `B=DIR`: a finished CREST search instead of a new one),
`--every-candidate`, `--cores N`; the search's own: `--no-irc`,
`--no-early-stop`. Each tier skips finished work, so a cut
step resumes with the same command; a failed IRC retries on the next `pot
ts`. A pot with one step takes it by default (`chemchi pot ts POT`).

## The consent points

1. **The bounds, the Search region and the solvent**, before `pot propose`
   and the plan (there is no default solvent: an ALPB solvent or `none`).
2. **The conformer search**, only when `pot ts` stops for it: name each
   flexible partner, its atom count, GFN2 on GFN-FF quick mode and the
   solvent; say a large search takes hours. Acceptance is `--crest-ok A`
   (`B`, `all`), asked once and never again on a resume.
3. **The plan's counts**, after `pot ts --plan-only`: starts (and strained ones),
   Coordinate grids, worst-case points and new grids, before `pot ts`. Its
   text also names each pool's conformers and lowest energy and the
   reference energy on the `ceiling:` line; read those lines, not
   `step.json`.

## Unattended

**Non-interactive scripts and harnesses only (no human present).** Never copy
`--crest-ok all` into an interactive session with a person: in interactive
work, always stop at the conformer-search consent point and ask before passing
`--crest-ok`. With no person present this is the one path: the caller supplies
the solvent and the Search region, `--crest-ok all` accepts the conformer
searches, every other input takes its default, and nothing asks.
```sh sequence
chemchi pot init POT --solvent NAME
mkdir -p POT/STEP/partners && cd POT/STEP
chemchi new --smiles 'SMILES' --no-focus --draft partners/A
chemchi pot propose partners/A --enumerate --atoms ...
chemchi pot ts FOLDER --crest-ok all
chemchi pot status FOLDER
```
Report the plan's `consent:` line and only verified saddles; when none
verified, say so. A changed solvent or a folder an older chemchi planned
needs a fresh step folder.

## Reading a step

`chemchi pot status FOLDER` (or `chemchi pot status POT STEP`) prints the
plan, the conformer pool, the funnel `Candidates → coordinates → grids →
guesses under the ceiling → OptTS → IRC saddles → verified`, one line per
grid, and one row per Candidate with something to report: its stage
(`no peak`, `above the ceiling`, `grids waiting`, `gate failed`, `job
failed`, `running`, `stopped`), its saddles and TS with every imaginary mode;
`--all` prints every row, `--json` every key. `chemchi pot species FOLDER`
lists the distinct verified species and reaction edges, with each species'
height. Heights are E(TS) − E(separated partners), one scale per step,
with the intrinsic barrier beside them; every saddle is numbered `ts-00`
up by height. A verified saddle has one imaginary
mode and both IRC ends minimised and identified; the IRC stops after 10 steps
each way, and one that barely leaves the TS runs once more with tight
thresholds before the verdict. A `first step` starts from the partners, a
`later step` from another step's product. A `!` line flags a TS to read
before building on it: `irc_not_converged`, `irc_short` or `ts_relaxed`.
A `prune:` line on `pot status FOLDER` or `pot status POT` means finished steps
are ready to prune: offer `chemchi pot prune FOLDER` (or `chemchi pot prune POT`
for every finished step in the pot), quoting the `frees` size, and run it only
on the person's yes. Pruning keeps each saddle in `ts-NN/` (without ORCA
scratch), folds timings into `step.json`, and deletes the grids (old paths
still resolve). A pruned step is final: widen in a new step folder.

## The outer loop

After a step, `chemchi pot frontier POT` lists the open, reachable verified
intermediates across steps with barrier (`height_kj`), `ΔE_kj` against the
step's start, spectators, `describe` hints and the best geometry; `--all`
adds branched and unreached ones, `--ceiling N` and `--top N` narrow it.
With a Target stored, `--sort target` ranks by proximity: a SMILES Target's
bond MCS and `Δformula`, or a motif's matched atoms, ready for `--atoms`.
Offer the person the next xtb step from the best row: a new step folder in
the pot, its partner drafted from the row's geometry with `chemchi new FILE
--charge C --mult M --draft partners/A`, then the step sequence again. Each
branch waits for the person's yes; there is no autonomous loop.
`chemchi pot status POT` shows every step, layer and preparation edge.

## Conditions, Target and preparation

- `chemchi pot conditions POT --solvent water --medium basic --ph 9.0`
  records the medium; `--reagent NAME[:ROLE]=SMILES` (or `=@JOB`) names a
  reagent; a non-aqueous pH needs `--acid-ref`, `--base-ref` and `--ref-pka`
  (water uses AcOH/AcO⁻ and NH₄⁺/NH₃).
- `chemchi pot target POT --smiles SMILES` (or `--motif NAME`) stores the
  Target; `chemchi pot target POT` searches every verified species for it.
- Before branching from a finished CREST `protonate` or `deprotonate` job,
  `chemchi pot check-prep POT JOB` ranks its sites by exploratory
  `ΔG_prep(pH)` and `pKa` (xtb isodesmic estimates, not barriers).
- `chemchi pot add POT JOB` registers a state job and walks its provenance
  to the step it came from (an ancestor outside the pot is printed as `not
  added, outside the pot`); `--edge KIND --from SRC --to JOB --reason TEXT`
  declares a preparation edge by hand. A step is never added.

## Routes

`chemchi pot route POT --to JOB` (or a species id from `pot target` or `pot
frontier`, with `--from SRC`) gives the minimax route. Reaction edges stay
inside one formula, charge, multiplicity, method and solvent; a preparation
edge carries no barrier, only its `ΔG_prep(pH)` when a pH is set. The pot
owns only `pot.json` and `refs/`.
