# A pot finds its steps

## Status

Accepted. Amends ADR 0077: the pot's document is `pot.json`, a step inside a
pot is found rather than registered, and `pot.toml` and `campaign.toml` are
refused with `rerun in a fresh folder`.

## Context

A pot listed its steps in `pot.toml`. `pot propose`, `pot ts` and `pot
species` registered the step they ran on, and registering walked the step's
partner headers and pool records back to the steps and jobs it came from,
inferring the edges between them from the files those headers named. The
list could go stale: a step moved out of the pot failed every query until it
was removed by hand, a step not yet registered was invisible, and an edge
inferred from a file path broke once that file was renamed, which a pruned
step does to its saddles. The pot was also the one TOML document left beside
JSON records.

## Decision

- **`pot.json`.** The pot's document holds only its `name`, `conditions`,
  `target`, the registered state and supplied `jobs` and the `prep_edges`
  declared or inferred between them. It lists no step.
- **A step is any folder under the pot holding `step.json`**, at any depth.
  The search skips hidden folders, follows no symbolic link and does not look
  inside a step, so a step's own folders never count as steps. A folder
  moved out of the pot leaves its graph; nothing is registered, and `pot add`
  refuses a step. A folder under the pot holding a record an older step kept
  instead of `step.json` is refused rather than skipped, and a found step in
  an older format is refused as its own actions refuse it.
- **A step's parent derives its edge.** `pot propose` records in `parent` the
  step a partner was derived from and the species id of that geometry (in the
  other step's charge and multiplicity). The pot derives the `add_partner` or
  `drop_fragment` edge from that species to the step's start, as the walk
  inferred it, but by species, so it survives renaming the file.
- **A job's walk stops at a step.** `pot add JOB` walks a job's headers to the
  jobs and the step it came from and records the edges; a step it reaches is
  not walked further. A state job named as an edge's child without a point
  stands for each of its frames whose species some step starts from, so the
  edge into a step needs no read of that step's provenance.

## Consequences

Every pot-level document carries schema 2, and `pot add --json` names
`added_jobs` and `total_jobs`. The order of a pot's steps is their path
order, each parent moved ahead of the steps that start from it, so a layer
starts at the oldest step that holds it. A step derived from a state job has
no `parent`; its link is the job's edge, matched to the step's start by
species.

Rejected: keeping TOML for hand-editing (one format is simpler, and `pot add`
and `pot conditions` remain the way to edit), and recording a state job as a
step's `parent`, which would name a job where the section names a step.
