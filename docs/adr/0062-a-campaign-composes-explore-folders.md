# A campaign composes explore folders into one route, layer by layer

## Status

Accepted (2026-11-26). Grilling settled all ten design questions, including
the outer-loop agent/human framing following ADRs 0071 and 0072.

## Context

An exploration answers one question in one folder: the reactions of one
molecule, or one pair, from one start, at one composition, charge, multiplicity,
method and solvent. With ADRs 0071 and 0072, single-step exploration is
deterministic, priority-ordered, and adaptively early-stopping with no LLM in
the inner loop.

A real study is not one folder. A product of one exploration becomes the start
of the next, through protonation, deprotonation, tautomerisation, splitting a
dissociated fragment, or adding a second reagent/catalyst partner. Blind
multi-step network explorers suffer an $N^k$ combinatorial explosion across
generations. Separating the workflow into:

1. a fast, deterministic 1-step `explore` inner engine,
2. an outer-loop human + agent strategist choosing which verified intermediates
   to prepare and branch from next, and
3. a strictly deterministic campaign bookkeeping layer composing explored
   folders and state jobs into one inspectable species graph

prevents combinatorial explosion while keeping every energy, species identity,
and route completely reproducible.

The per-folder route table cannot see the folder next door, and `ts/index.json`
does not yet expose distinct verified intermediate species for outer-loop
branching or fast cross-folder indexing. That is the gap.

## Decision

- **A campaign is a named manifest (`campaign.toml`) in a campaign folder.**
  Members are explore folders and state jobs (`protonate`, `deprotonate`,
  `tautomerize`, `add_partner`, `drop_fragment`, and hand-supplied structures).
  The campaign owns only its own manifest and derived index/view files; it
  references members by relative path and never copies, moves or rewrites a
  member folder. Manifest updates are atomic (write temp + rename). A missing,
  moved or unreadable member is a named error, never a silent skip.
- **Membership is explicit in `campaign.toml`, seeded by provenance walking.**
  `campaign init` creates the manifest; `campaign add` registers an explore
  folder or state job and walks recorded provenance (`provenance.json` and
  leading `# chemchi ...` header lines) to pull ancestor jobs/folders
  automatically when resolvable. Edges that provenance cannot express (such as
  hand-supplied structures or explicit partner additions) are declared via
  `campaign add`.
- **Species identity uses chemchi's one bond rule.** A species node is keyed by
  its canonical connectivity graph (`core.geometry.bonds`, element + bond
  adjacency) plus `(charge, mult)`. When RDKit perception succeeds, canonical
  SMILES, fixed-H InChIKey, Hill formula, fragment breakdown, and CIP
  stereocentre labels are attached as metadata (never a crash if perception
  fails on a metal or hypervalent intermediate).
- **Per-folder compact species summary (no block on `explore.md` rewrite).**
  Each explore folder exposes a compact machine-readable species/intermediates
  summary built directly from its existing `scans/*/saddle.json` records and
  verified IRC ends (`rc`, `pc`) — no rewrite of `explore.md` is required as a
  prerequisite. Each summary records the folder's `(formula, charge, mult,
  method, solvent)`, its entry start species, its distinct verified species
  nodes (with lowest energy, lowest barrier/height, fragment list, and best
  geometry pointer), and its verified reaction edges. Both the outer-loop
  agent/person (deciding what to branch next) and the campaign graph reader
  consume this compact summary without re-reading raw `scans/` folders.
- **Two edge kinds, strict composition + method layers.**
  - A **reaction edge** is a verified saddle from an explore folder carrying
    its two species ends, TS absolute energy, imaginary mode, and folder/scan
    pointer.
  - A **preparation edge** links species across a state or composition change
    without a single verified TS: `protonate`, `deprotonate`, `tautomerize`,
    `add_partner`, `drop_fragment`, or `supplied`.
  - A **layer** is uniquely identified by `(formula, charge, mult, method,
    solvent)`. Every reaction edge stays inside one layer. Method or solvent
    mismatches inside a layer are a named error — the campaign never silently
    mixes gas-phase and solvated or GFN2 and DFT energies on one scale.
  - Protonation, deprotonation, partner addition/removal, **and**
    tautomerisation are all preparation edges, never zero-barrier hops, so a
    route cannot silently teleport across an unverified tautomer barrier.
    Preparation edges report the two species' energies separately and invent no
    proton or reagent chemical potential (declared external references may be
    considered in a future ADR, never as a default).
- **Heights are absolute against one explicit start.** Inside a layer, every
  route height uses stored absolute energies at that layer's method and solvent
  against an explicit start conformer: by default the layer's declared entry
  conformer (always printed in the output header), overridable via `--from
  JOB[:POINT]`. The headline is the minimax route: the lowest, over connected
  reaction routes inside the layer, of the route's highest TS above that start.
- **CLI-first query surface.**
  - `chemchi campaign init` / `add` / `status` manage and inspect the campaign.
  - `chemchi campaign route --to JOB[:POINT] [--from JOB[:POINT]]` maps the
    target geometry to its species node and reports every connected route,
    cheapest first (folder, saddle, reaction, TS above start, imaginary mode).
    A cross-layer path is reported as a sequence of within-layer route segments
    joined by named preparation edges, with barriers quoted only inside each
    layer. An unconnected target prints `no connected route`, never a blank or
    a local-only number.
  - TUI campaign visualisation and interactive target selection follow in a
    separate ticket after the CLI lands.
- **The campaign is bookkeeping, not a decision-maker.** It chooses no product,
  region, ceiling, state change or level. Those remain the person's, through
  the same consent points; the agent proposes which intermediates to branch.

## Settled grilling decisions

1. **Layer rule & tautomer hops:** Layer = `(formula, charge, mult, method,
   solvent)`. Tautomerisation (`tautomerize`) is a preparation edge, never a
   zero-barrier hop.
2. **State-edge energy:** Report endpoint energies separately; invent no proton
   or reagent chemical potential in v1.
3. **Start reference:** Explicit layer entry conformer by default (always
   printed), overridable via `--from`.
4. **Membership & provenance:** Explicit `campaign.toml` manifest with
   `campaign add` walking `provenance.json` and `# chemchi ...` headers to pull
   ancestors automatically.
5. **Per-folder route dependency:** Unblocked — build directly from existing
   `scans/*/saddle.json` + verified IRC ends via a new compact per-folder
   species summary; no prerequisite rewrite of `explore.md`.
6. **Manifest & ownership:** `campaign.toml` inside the campaign folder,
   atomically updated; member folders are read-only; missing/changed/mismatched
   members raise named errors.
7. **Query surface:** CLI-first (`campaign init/add/status/route` + per-folder
   intermediates summary); TUI view in a follow-up ticket.
8. **Scale & caching:** Per-folder species summary acts as the per-folder cache
   (rebuilt when the folder's ranked/verified view updates), so campaign queries
   read one small JSON per explore folder instead of walking `scans/`.
9. **Alternatives:** Explicit `campaign.toml` beats a manifest-less tree walk
   so unrelated scratch folders are never pulled in and preparation edges are
   auditable.
10. **Outer-loop agent summary:** The per-folder compact species summary serves
    both the campaign composer and the human + agent outer loop (distinct
    verified intermediates, lowest barriers/heights, fragment breakdown,
    SMILES/InChIKey metadata, and best geometry pointers).

## Consequences

- The campaign is a deterministic read/composition layer over outputs that
  already exist; it adds no chemistry and no new QM level.
- Single-step `explore` immediately gains a compact machine-readable
  intermediates view usable by humans and agents even outside a campaign.
- Routes crossing protonation, tautomerisation, fragment loss, or reagent
  addition are reported as layer-by-layer sub-routes joined by named
  preparation edges; barrier numbers are strictly well-defined inside each
  `(formula, charge, mult, method, solvent)` layer.
- Implementation splits cleanly into four tickets: (1) per-folder species
  summary, (2) `campaign.toml` manifest + provenance walk + preparation edges,
  (3) cross-folder species graph + `campaign route` minimax query + skill docs,
  and (4) TUI campaign surface.
