# Multi-step campaigns: steering generations without combinatorial blow-up

> Prefer the unified `chemchi pot` workflow in `pot.md`; `chemchi campaign` is a thin alias.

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
   `chemchi campaign status DIR` to see every member, layer, preparation
   edge and stored Target (and flag any method/solvent mismatch). Run
   `chemchi campaign route DIR --to JOB` — or pass a species id printed by
   `campaign target`, and add `--from SRC` to override the default layer
   entry start — to list every connected route cheapest-first by minimax
   highest TS above the explicit start.

## Searching for a target

When the person names what chemistry they want (a functional-group Motif or an
exact species), store it as the campaign's Target and query it as generations
finish — never by walking `scans/` by hand and never autonomously:

1. **Record the Target at `campaign init` time.** Right after
   `chemchi campaign init DIR --name NAME`, store the Target with
   `chemchi campaign target DIR --motif NAME` (a `describe` catalogue name or
   raw SMARTS) or `chemchi campaign target DIR --smiles SMILES` (optional
   `--mult M`). It persists in `campaign.toml` and appears in
   `chemchi campaign status DIR`.
2. **Re-query after every generation.** After each generation finishes, run
   `chemchi campaign add DIR FOLDER`, then `chemchi campaign target DIR`. It
   searches every verified species of every explore member (IRC ends of
   verified saddles only, never unverified scan endpoints or conformer pools),
   names the fragment holding each match, and ranks Target species
   cheapest-first by minimax route height, with unreachable ones last as
   `no connected route`. Failed perceptions are counted as `not searched`,
   never dropped silently.
3. **When not reached, work backward and ask at every branch.** If no verified
   species matches or none is reachable, work backward from the Motif to the
   nearest verified precursor in `chemchi explore FOLDER --species`. Propose
   the next preparation (CREST `deprotonate`, `protonate` or `tautomerize`,
   dropping a spectator fragment, or adding a partner) or an exploration scoped
   with `--atoms` to the closure atoms. Wait for the person's yes at every
   branch — there is no autonomous mode.
4. **Check a hypothesised route link by link.** When the person states a
   hypothesised route, check each link against verified species and say which
   links exist and where the first missing link sits.
5. **Stop at the first reachable Target species.** Report the route with
   `chemchi campaign route DIR --to JOB` (using the Target species' id from
   `campaign target`) with per-layer minimax heights and preparation edges,
   flag a high xtb height, and ask before looking for cheaper routes or
   refining.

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
