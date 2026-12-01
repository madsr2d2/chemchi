# A unimolecular reaction starts from its conformers

Superseded in part by ADR 0064: the product screen it names is removed; the one conformer search stands. Amended by ADR 0081: the pool, whatever its source, lives in `pools/A/`. Amended by ADR 0082: one molecule is the single-partner case of the one planning path, and its pool, whatever its source, has one record in the step's `pools` section.

## Status

Accepted. Amends ADR 0023 for one molecule; ADR 0022's reference and ADR
0024's scans apply unchanged.

## Context

ADR 0023's Start pool is the poses of one unbiased xtb docking, and its
shortlist scores a Candidate by the forming bonds' distances between the
partners. A unimolecular reaction has no second partner to dock and no
partner-to-partner contact: its only conformational freedom is the molecule
itself. #331 brings one molecule into scope.

## Decision

- **The pool is the molecule's conformers, and there is no docking.** A
  flexible molecule's pool is its one conformer search's own conformers at
  `crest/A`, read directly and not re-optimised (ADR 0022's reference rule). A
  rigid molecule's pool is an RDKit ETKDG ensemble of 10, each optimised at
  GFN2 under `conf/`; a member whose optimisation changes the molecule's bond
  graph is not a pool member.
- **The one search is ADR 0026's.** A flexible molecule's search is
  identified, consented (`--crest-ok A`), floored and refreshed by ADR 0026
  like a pair's, and waited on in its one-hour chunks. A rigid pool starts no
  search, so it is stated in the plan and asks for no search consent.
- **The start is ADR 0023's over that pool.** A forming set shortlists the 3
  lowest sums of its forming bonds' distances, inside the molecule, ties to
  the lower energy; a set that forms no bond shortlists the 3 lowest energies.
  The push, the choice and the duplicate thresholds are unchanged, except
  that duplicates compare all sorted heavy-atom distances per element pair.
  The Aligned stage is skipped.
- **The reference is the lowest pool conformer.** `reference.json` holds one
  entry, and a first step is one with the molecule at one end.

## Consequences

The one search is the only step that can cost hours; the rigid ensemble costs
seconds. The screen has no partner SMILES to embed: before `reference.json`
exists it optimises the molecule from its job geometry at GFN2, and the
reference replaces that base at `--plan`. `plan.json` names the pool's source
(`crest/A` or `conf/`) and reads its count and lowest from it, so the folder
has one truth for the pool as it has one for the search.

Rejected: docking the molecule against itself, which has no meaningful
partner contact and would add a job for no new information; copying the CREST
conformers into `conf/` or re-optimising them, which creates a second energy
for every member; running CREST for a rigid molecule, which pays for a search
the molecule does not need; and identifying the one search outside ADR 0026,
which would keep a second identity and consent record.
