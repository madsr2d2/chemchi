# The reaction workflow explores enumerated Bond-change sets
Superseded in part by ADR 0064: the product screen and the scan kinds it introduced are replaced by Coordinate grids.
Amended by ADR 0023: every Candidate under the ceiling is searched (no top-K), the third consent counts N starts, and a Candidate's start is chosen by its push.

The reaction workflow now starts from the partners alone and **enumerates** the Bond-change sets they could undergo, rather than having the agent propose one. chemchi enumerates every set within a bound on how many bonds form and break (two and two by default, with at most five changes in all; the person sets all three). For two partners, at least one bond must form between them. It keeps only sets whose product RDKit can give valid bond orders, and counts symmetry-equivalent sets once. The result is a ranked list of **Candidates**, which cheap tiers then prune before the chain spends any transition-state search:

1. An optional **Search region**, the atoms the person allows to change bonding.
2. A GFN2 optimisation of each product molecule. A product whose graph changes is dropped.
3. An **Energy ceiling** on the reaction energy, which the person sets after seeing the counts. +60 kcal/mol is the default.
4. A **push** from each Candidate's Aligned EC, whose energy peak orders the Candidates for NEB-TS.

The person answers three consent points, each showing counts and estimated time:
- after enumeration, choosing the bounds, region and solvent;
- after the product screen, choosing the ceiling;
- after the pushes, choosing how many go to NEB-TS.

A single reaction is a restricted exploration, not a separate workflow. A given product keeps only the Candidates whose product graph is that product. A given mapped reaction is the one Candidate.

`reaction.md` and `propose --class` are removed, and so are the hit-rate runner and its set, which measured the agent's choice of a Reacting pair. `explore.md` takes the partners to a table of reactions found, and `refine.md` takes a row's Seed set to a higher level in ORCA. chemchi gains `chemchi explore`, which owns the chain over the Candidates. It is resumable, runs within the person's budget, runs its small jobs several at a time, and makes every job an ordinary folder. The benchmark's procedure arm becomes a caller of it, so the benchmark measures what ships.

No Candidate is skipped because another Candidate's IRC already reached its reaction: its own Aligned EC and Target complex can lead to a lower saddle. Saddles are merged by the existing duplicate rule. The table has one row per observed reaction, listing each distinct TS by barrier.

The product screen runs xtb as an internal calculation in a temporary folder, as `chemchi describe --fukui` already does for its Fukui indices. (Amended 2026-11-18: `chemchi sites` is replaced by `chemchi describe`, ADR 0063.) It writes no job, so the decision that chemchi writes no xtb jobs stands. Its solvent is the run's ALPB solvent, or none in the gas phase, so one solvation model runs through every tier (ADR 0017).

The reasons are measured on the TS-tools set, whose 59 two-partner reactions come from only 14 pairs, with up to twelve reference reactions per pair:
- **Coverage.** The nine named classes reproduce 6 of the 59, because every in-scope reaction changes at least two bonds. Thirteen SMIRKS templates reproduce 38. Generic enumeration at two and two reaches 49, and all 27 one-molecule reactions.
- **Cost of enumeration.** Degree and valence checks bring 8.4 million raw combinations to 23,014. Symmetry brings them to 6,575, in about two minutes. RDKit's canonical SMILES of a set encoded with three bond types gives exactly the classes chemchi's isomorphism search gives, in 1.2 s.
- **Cost of the screen.** It optimised 4,427 product species in 116 s on 8 cores. Product stability left 2,560 Candidates and a +60 kcal/mol ceiling left 426, keeping 48 of the 49 reachable references.
- **Ordering.** The reaction energy orders the Candidates only weakly (the reference is in the top ten for 34 of 48), so it orders the work and does not cut it below the ceiling.

Prior art. Bond-based elementary-step exploration is not new. SCINE Chemoton defines an elementary step as a bond rearrangement and searches reactive pairs for TS guesses at network scale; KinBot generates saddle guesses from gas-phase reaction families and validates them by IRC; RMG enumerates reactions from a family database and takes rates from rules rather than a TS per reaction; ReactionAtlas (2026) proposes TSs with a diffusion model and validates them with an ML force field, reaching about 47,000 reactions from eight seeds; the CREST nanoreactor and SCM's Reaction Discovery find products by compressed reactive MD. As far as a survey of the published tools found, none combines a bounded per-pair enumeration, a separate cheap product screen, a top-K TS chain and consent points on the person's own ORCA. Chemoton is the nearest engine, and ReactionAtlas the nearest evidence that rule-free discovery scales; the gap this ADR buys is packaging, not chemistry.

Rejected:
- **Keeping the agent's class-and-atoms proposal as the default.** It cannot express most of the set's reactions.
- **SMIRKS templates as the generator.** They find only what someone wrote a template for. They may return later as labels on Candidates.
- **Adopting SCINE Chemoton as a backend.** It keeps its state in MongoDB and runs calculations through its own workers, while chemchi's chain is visible ORCA jobs. Its bond-based trials, site filters and stepwise push are what this design borrows.
- **Running the product screen as ORCA jobs.** That is thousands of folders for a screen.
