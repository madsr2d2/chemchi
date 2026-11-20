# The Start pool and the push-chosen start

_Amended by ADR 0024 and ADR 0060. Superseded in part by ADR 0065: for two partners each Candidate starts from its own Aligned ECs, and exploration does not dock._

## Status

Accepted. Supersedes ADR 0016's Reacting-pair proposal and the docking half
of ADR 0013; amends ADR 0020's top-K and third consent.

## Context

The exploration workflow docked once per **Reacting pair** and kept only the
lowest pose of each guest conformer. That repeated a docking per distinct
bond, discarded almost every pose DOCKER optimised, and made the Reacting
pair the one atom pair the whole set was biased toward even though every
later stage already reads the whole Bond-change set. The `--top` prune by the
push peak rested on a weak signal, and a Candidate's closest start was often
not the one whose push was cheapest.

One measured run of benzyl alcohol + DMDO needed seven dockings for 27
Candidates; one unbiased docking took 4 min 19 s instead of 7 min 24 s,
stayed within −23.2 to −3.8 kJ/mol of the separated partners, and still
reached every reaction site. Free re-optimisation of all 48 poses moved under
0.001 Å, changed energy by at most 0.2 kJ/mol, and changed no bond.

## Decision

- **One docking, no bias.** A Reaction folder holds the `chemchi dock` jobs
  under `dock/`, in the run's solvent, with each flexible partner's chosen
  conformers (ADR 0024 amends this to `xtb dock`, and #377 to `--conformers`
  spread through the ensemble, N from each side). Exploration never passes
  `--host-atom` or `--guest-atom`; with neither, no `BIAS` block is written.
  DOCKER's topology check stays on, and a pool DOCKER emptied is docked once
  more without it, the emptied job moved aside as `dock-topology`.
- **The Start pool is every pose.** An xtb job reads as every optimised
  pose, numbered from 1 upward as it is first read and labelled `guest G ·
  structure N` or `host G · structure N`. Reads list every pose; the
  duplicate rule applies to the shortlist and the pool's distinct count,
  never to what a read lists.
- **A Candidate's start.** Shortlist the run's `--starts` distinct poses,
  from different docked conformers while another has one left, closest by the
  sum of the distances of every bond the set forms, inside a partner as well
  as between partners; resolve the set onto each pose with `propose
  --resolve`'s symmetry choice; ties go to the lower energy. Push every
  shortlisted start under `c<rank>/ec-G/`, then choose the one whose Target
  complex holds the product, and among those the lowest absolute push top.
- **`--starts N`.** How many starts get the TS search, default 1, stored in
  `candidates.json`. The shortlist grows to N above 3. Raising N and running
  again adds starts to the same folder. Known reactions (`--mapped`,
  `--product` and the benchmark's given lines) default to 3; open
  exploration stays at 1.
- **A chosen start with no TS.** `job failed` hands over to the next
  shortlisted start; `another reaction`, `gate failed` and the like are
  results, and the remedy is a higher `--starts`. A start that reads
  `barrierless, product reached` is the Candidate's answer.
- **Duplicates.** Two poses or two Aligned ECs are one when their energies
  are within 0.4 kJ/mol and their sorted partner-to-partner heavy-atom
  distances, per element pair, agree within 0.15 Å. A start that relaxes to
  an earlier Aligned EC stops as `same as ec-G`, with no replacement.
- **Every Candidate under the ceiling is searched.** `--top` is removed, and
  `--ts --ceiling X` lowers the ceiling there. The third consent line stays
  "N Candidates, about T minutes, go?"; at N = 1 it names the run-off risk
  and that raising N is the remedy.
- **Schema 2.** The set file and `candidates.json` carry no `reacting_pair`,
  add `starts`, and store their energies in kJ/mol. Every reader refuses a
  schema-1 file by name.
- **A complex that reacts while docking.** A pose whose bonds changed is
  never a start. A Candidate whose product matches it reads `barrierless,
  product reached`; any other reaction is listed once in `explore.md`.

## Consequences

The Reacting pair is retired from the set file, `candidates.json`,
`propose`'s output, the glossary and the skill. The per-pair route in
`chain.Plan` and the benchmark arm, and `--peak-guess` with it, are deleted.
The benchmark's `--tree` dry mode reads a Reaction folder's
`c<rank>/ec-G` chain, and its plan with no pool names the shortlisted pose
`G`. Measurements that need real binaries — the per-pair baseline, the
benzyl alcohol + DMDO rerun, and the 14-pair pool line — leave this record
for their own issue, since each waits for the person's go.

## Amended 2026-11-17: the docking is named by its pair

The docking folder's jobs are `a<N>-b<M>`, partner A's conformer N with
partner B's conformer M, where this record said `guest` and `host` jobs whose
roles followed from the conformer counts. A pose reads `A7 · B1, structure 3`
where it read `guest G · structure N` or `host G · structure N`, and the
shortlist's "different docked conformers" is different `(a, b)` pairs. ADR 0060
records why.
