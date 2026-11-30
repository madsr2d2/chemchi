# The docking is named by its pair

_Amended by ADR 0065: an exploration no longer docks; a supplied partner's conformers feed its Aligned ECs, and the docking this record describes is `chemchi dock`'s alone._

_An older tree's `dock/g<N>` or `dock/h<N>` entry is no longer refused: the schema checks on `plan.json` and `pool.json` are the only refusal of an older folder._

## Status

Accepted. Amends ADR 0023's docking jobs and pose labels, and ADR 0051's line
that the docking's host and guest follow from the conformer counts.

## Context

An exploration docked "the guest's" `g<N>` jobs and "the host's" `h<N>` jobs,
and which partner was the guest came from the conformer counts, with atom counts
and then A before B to break ties. A refreshed search can change which partner
has more conformers, and the plan then chose the roles again. The docking
writer skips a job whose `job.xtb` exists without asking whom it was made for,
so a job written for one partner could be reused as the other's: `g1` of one
run and `g1` of the next could hold different molecules under one name.

## Decision

- **The names are the pair.** A job is `dock/a<N>-b<M>/`, partner A's upstream
  conformer N with partner B's conformer M, whatever the counts. A is the first
  partner of the Candidates document and B the second. The pairs are the union
  of the chosen `(a, 1)` and the chosen `(1, b)`, with `(1, 1)` once, never
  the product of the two lists. Their numbers are the upstream job's own, so a
  spread through twenty conformers gives `a1`, `a7`, `a14`, `a20`.
- **The fixed side is conformer 1, and comes first.** `a7-b1` runs
  `xtb dock b.xyz a.xyz` under the header `A7 onto B1`; `a1-b3` runs `xtb dock
  a.xyz b.xyz` under `B3 onto A1`; `a1-b1` places B onto A1. `a.xyz` and
  `b.xyz` carry each partner's own atoms and its charge and multiplicity on the
  comment line. A pose's atoms follow the operands, as they always did with a
  guest-first pose, and the duplicate rule and the set's resolution read it
  through the mapping, not the order.
- **`chemchi dock --labels A B`** writes this tree for the two jobs given, in
  that order. Only `A B` is read, only with the xtb form, and
  `--host-points` and `--guest-points` are then A's and B's conformers. A
  repeated, zero or missing point is refused before a folder exists; a point is
  never renumbered. Without `--labels` the command and the `g<N>`/`h<N>` tree
  it writes are unchanged, and every reader still reads them with their old
  labels and numbering, since standalone dockings are not explorations.
- **A pose is `A7 · B1, structure 3`.** `pool.json` is schema 2, rows exactly
  `point`, `a`, `b`, `structure`, a pose pinned by `(a, b, structure)`. A pair
  that finishes later takes the next point; no pose is renumbered. The plan's
  docking rows are `point`, `label`, `a`, `b`, `structure`, `energy_eh` in
  `plan.json` schema 6; a one-molecule plan's rows keep `side` and `guest`. The
  shortlist's diversity is over `(a, b)`.
- **Provenance is checked where the plan would reuse the work.** The request
  (`dock/request.json`, schema 2) records `partners`, the two upstream dock
  jobs relative to the Reaction folder (`crest/A`, `pool/B`, `partners/A`). A
  plan that finds `a<N>-b<M>` jobs and a request that records no partners, or
  other ones, refuses before it probes a binary or writes a file, and says to
  rerun the plan in a fresh folder. The explicit rewrite routes of ADR 0051
  (`--poses` over an unfinished docking, a lower cap, a changed supplied
  pool) still delete `dock/` and record the new partners. A standalone
  `dock --labels` reuses an existing `a<N>-b<M>` job only when its `a.xyz` and
  `b.xyz` are byte for byte what it would write, because a partner file's
  comment carries only a charge and a multiplicity; otherwise it refuses.
- **An older tree is refused, never read.** Every `explore --plan`, `--ts` and
  `--status` first refuses a folder with a direct `dock/g<N>` or `dock/h<N>`
  entry (a directory, a file or a link, never followed), a `pool.json`,
  `plan.json` or `request.json` of another schema, or one that exists and
  cannot be read or parsed; an absent record is normal. The message names the
  entry, record or schema and ends `rerun the plan in a fresh folder`. It
  replaces ADR 0031's `--ts`-only refusal of an old plan and applies to a
  one-molecule folder's shared plan and request too. A standalone docking and
  `geom` and `energies` are not explorations and are never refused.
- **Not a molecule identity.** The check says the folder was made from these two
  upstream jobs, not that a job's molecule is unchanged, and it does not
  invalidate a docking when a search is refreshed.

## Consequences

A conformer-count change renames nothing and reuses nothing for the other
partner: the same pair is always the same job. A refreshed search whose lowest
conformer differs makes a later `dock --add` refuse at the first job it would
have reused, where it used to adopt the old pose silently; a plan whose jobs
all exist still reuses them, as it did. Invalidating a docking on a refreshed
search stays out of scope, and so does a global molecule identity.

Rejected: keeping roles and writing the partner into each job (the name would
still change with the counts); a Cartesian product of the two lists (N times M
dockings for no new start); and renumbering by position, which would make two
runs of one folder disagree about `a2`.
