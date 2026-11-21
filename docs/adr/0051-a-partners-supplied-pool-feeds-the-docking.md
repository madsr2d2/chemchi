# A partner's supplied pool feeds the docking

_Amended by ADR 0065: an exploration no longer docks; a supplied partner's conformers feed its Aligned ECs, and the docking this record describes is `chemchi dock`'s alone._

## Status

Accepted. Amends ADR 0028 for a two-partner plan; ADR 0027's docking, ADR
0022's reference and ADR 0026's identity rule apply unchanged. Amended by ADR
0060: the docking's roles no longer follow from the conformer counts.

## Context

ADR 0028 lets a one-molecule plan take a finished conformer search as its
whole Start pool, and leaves a two-partner run out: a pair's Start pool is its
xtb docking, so `--pool` was refused. The refusal also costs what ADR 0028
exists to save. A 130-atom host–guest exploration needs a
finished search that holds 752 conformers from 20 hours of CREST, made
with `crest job.xyz --gfn2 --alpb water` from another branch. Its identity is
not the one ADR 0026 checks, so the plan refuses it as `crest/B`; and without
`--pool` there is no other way in.

A pair derives a search per flexible partner, but each partner's conformers
are only the docking's input. One partner's finished search can replace that
partner's search without touching the docking, the Start pool, or the scans.

## Decision

- **The flag names the partner.** `--pool DIR` keeps its one-molecule meaning;
  a pair takes `--pool A=DIR` or `--pool B=DIR`, repeatable. A bare `--pool
  DIR` on a pair is refused, naming the `PARTNER=DIR` form, and a partner
  named twice is refused.
- **What is copied is ADR 0028's.** The same reading, element-composition and
  bond-graph checks and renumbering into the partner's atom order, written to
  `pool/<name>/conformers.xyz` with `pool/<name>/provenance.json`: the
  search's path, frame count, lowest energy, digest, identity or the reason it
  cannot be read, and the note that it is not the plan's search. The record
  also carries the molecule's own charge and multiplicity, since a pool has no
  job input for the docking to read them from.
- **No search runs for that partner.** The searches the plan decides exclude it,
  so nothing derives, resumes or waits for it; `--crest-ok`, `--crest-floor` and
  `--refresh-crest` naming it are refused as they are beside a one-molecule
  supplied pool. CREST is resolved only when some partner's search is derived.
- **It feeds the docking, and the Start pool stays the docking's.** A
  supplied partner's dock job is `pool/<name>`, its conformer count is that
  pool's frames, and the docking's chosen conformers follow from them as
  before (ADR 0060 replaces the docking's host and guest, which followed from
  the counts, with the fixed pair names `a<N>-b<M>`). A Candidate still scans from the docking's poses.
- **The reference is that partner's pool's lowest frame.** `reference.json`'s
  entry reads `job: pool/<name>, source: supplied`, as a one-molecule
  reference reads its pool. A replan that copies a different search rewrites
  the reference; the same one is kept.
- **The records are per partner for a pair.** `plan.json`'s `pool` becomes
  `{"A": {"source": "derived"}, "B": {"source": "supplied"}}` (`rigid` for a
  partner whose draft is its pose), where it read `{"source": "dock"}`;
  `crest` keeps only the derived searches. `--status --json` carries the same
  per-partner entries, and `--status` prints one line per supplied partner:
  `pool B: supplied · 752 conformers · lowest … Eh · from host_search (identity
  unreadable, not this plan's search)`.
- **A replan keeps it.** A second `--plan` without `--pool` keeps the folder's
  supplied pools, as ADR 0028 does; one with `--pool` re-copies that partner's
  search and rewrites its provenance. A different search also rebuilds the
  docking, whose poses came from the old one; the same search leaves it alone.
- **A supplied pool is readable as a pool.** Its folder is a conformer path
  numbered by frame, and its charge and multiplicity come from its
  provenance, so the docking takes `pool/<name>` as it takes `crest/<name>`.

## Consequences

Hours already spent on one partner are not paid again, and a pair can run when
one partner's search cannot be reproduced. The cost is the same as ADR 0028's,
now per partner: the plan cannot say whether a supplied search sampled enough,
only where it came from and what recipe made it, and the barrier is measured
from that pool's lowest conformer.

Rejected: merging several searches into one partner's pool; re-optimising
supplied conformers, which gives every member a second energy; supplying a
pool to a rigid partner, whose own draft is already its pose; and letting a
supplied pool become the pair's Start pool, which would remove the docking the
Candidate shortlist and the two-partner geometry depend on.
