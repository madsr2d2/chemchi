# A finished search can supply the pool, and the folder says so

## Status

Accepted. Amends ADR 0027. Amended by ADR 0080: the pool's record is a section of `step.json`, and a changed pool is told by the identity the reference names. Amended by ADR 0082: a supplied pool's record has the shape every pool's has, its search's origin and recipe as its `inputs`.

## Context

ADR 0027 gives a flexible molecule's Start pool to its one `crest/A` search,
and ADR 0026 makes that search checkable: runtype, levels, quick flag,
constraints file and input geometry. That is the right rule for a search the
plan starts. It refuses a person's finished search made with a different
recipe or from a different geometry, even when its conformers are exactly a
pool — so hours already spent are paid again, or the run cannot happen.

A 130-atom host–guest reaction is the case. Its reactant's finished ensemble,
kept under another branch of the study, holds 84 conformers at GFN2/ALPB, all
with the reactant's bond graph, spread over a narrow energy window. It was made
with `nci-mtd`, one level, and a constraints file, from that branch's
reactant. It cannot be `crest/A`, and it is a good pool.

## Decision

- **A supplied pool is a fourth pool source.** `explore --plan --pool DIR`
  copies a finished search's `crest_conformers.xyz` into the Reaction folder
  as `pool/conformers.xyz`, and records the search beside it in
  `pool/provenance.json`: its path, frame count, lowest energy, the file's
  digest, the identity its own inputs carry or the reason they cannot be read,
  and the note that it is not the plan's search. `plan.json`'s source is
  `supplied`.
- **It claims less, not more.** The line reads `pool: supplied · 84
  conformers · lowest … Eh · from rc_search (nci-mtd, not this plan's
  search)`. ADR 0026's guarantee is that no folder claims a search it cannot
  prove; a supplied pool keeps it by claiming only what it can.
- **No search runs.** No `--crest-ok` is asked, `--crest-floor` and
  `--refresh-crest` are refused beside it, and the plan resolves xtb only.
- **The same molecule only.** A source whose atom count or element sequence
  differs is refused, naming both formulae. A frame whose bond graph differs
  from the molecule's is not a refusal: the pool's own rule already excludes
  it from the shortlist.
- **The reference is the supplied pool's lowest conformer**, as it is for any
  pool (ADR 0022). A changed supplied pool rewrites `reference.json`; the same
  one on a replan is kept.
- **A rigid molecule may take one too**, since the person naming a pool
  chooses better conformers than the 10-member ETKDG ensemble.

## Consequences

The identity check keeps its force for searches the plan starts, and a person
with an older run gets a pool without a second search. The cost is that a
supplied pool's quality is the supplied search's: the plan cannot say whether
it sampled enough, only where it came from and what recipe made it. The line
says that much, and the skill tells the person the barrier is measured from
the supplied pool's lowest conformer, which need not be the one an earlier
production run used.

Rejected: importing the conformers without a provenance record, which would
make the pool unauditable; re-optimising them under `pool/`, which gives every
member a second energy (ADR 0022); and relaxing ADR 0026 for a matching
`crest/A`, which would make the identity line mean nothing.
