# Multi-step campaigns: steering generations without combinatorial blow-up

A single exploration folder finds one generation of reactions at one formula,
charge, multiplicity, method and solvent. Multi-step mechanisms chain
generations through protonation, deprotonation, tautomerisation, fragment loss
or adding a second reagent or catalyst.

Your role beside the person is the outer-loop strategist: let each folder's
exploration stay fast and deterministic, inspect its distinct verified
intermediates with `chemchi explore FOLDER --species`, propose only the
chemically productive intermediates worth branching next (rather than branching
blindly from every side product), and let `chemchi campaign` do the
deterministic cross-folder bookkeeping and minimax routing.

## The outer-loop workflow

1. **Inspect a finished generation.** Run `chemchi explore FOLDER --species`
   (or `--species --json`) to read the distinct verified species, their
   formulas, SMILES, minimax barriers, lowest-energy `.xyz` pointers and
   fragment breakdowns without walking raw `scans/`.
2. **Propose the next step and wait for the person's yes.** Filter out
   dead-end side products and xtb artifacts. Propose which intermediate to
   branch from and what preparation it needs — a CREST `deprotonate`,
   `protonate` or `tautomerize` job, dropping a dissociated spectator fragment,
   or pairing it with a catalyst or reagent for a new exploration folder.
3. **Register members in the campaign.** Initialize once with
   `chemchi campaign init DIR --name NAME`, then register each finished
   generation with `chemchi campaign add DIR FOLDER`. `add` walks recorded
   provenance (`provenance.json` and leading `# chemchi` headers) to pull
   ancestor folders and infer preparation edges automatically; pass
   `--no-walk` to register only the named folder.
4. **Declare explicit preparation edges when provenance cannot.** When a next
   generation starts from a hand-supplied structure or an edited fragment,
   declare the link with
   `chemchi campaign add DIR FOLDER --edge supplied --from SRC --to JOB --reason TEXT`.
   The six preparation edge kinds are `protonate`, `deprotonate`,
   `tautomerize`, `add_partner`, `drop_fragment` and `supplied`.
5. **Inspect layers and query minimax routes.** Run
   `chemchi campaign status DIR` to see every member, layer and preparation
   edge (and flag any method/solvent mismatch). Run
   `chemchi campaign route DIR --to JOB` (or add `--from SRC` to override the
   default layer entry start) to list every connected route cheapest-first by
   minimax highest TS above the explicit start.

## Layer and energy rules

- **Layers are strict `(formula, charge, mult, method, solvent)`.** Reaction
  edges (verified saddles) stay inside one layer. `campaign route` refuses to
  mix mismatched methods or solvents on one barrier scale.
- **Preparation edges never carry a barrier.** Protonation, deprotonation,
  partner addition, fragment removal and tautomerisation are all reported as
  non-barrier preparation transitions with their endpoint energies shown
  separately. A route never silently teleports across an unverified tautomer
  hop or invents a proton chemical potential.
- **Unconnected targets say so.** When no verified path connects the start to
  the target, `campaign route` prints `no connected route` — never a blank or
  an unanchored local number.
- **Members are strictly read-only.** The campaign owns only `campaign.toml`
  in its own folder and never modifies any member folder; a missing or moved
  member is a named error.
