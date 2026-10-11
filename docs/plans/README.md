# Plans archive

This directory once held the plans orcamon was built from, written for the
opencode `agent-plan` workflow: one `PLAN_ORCAMON_*.md` per plan, each with a
run log `PLAN_ORCAMON_*_PROGRESS.md` the orchestrator kept.

That workflow is retired. Work is now tracked as GitHub issues — see
`docs/agents/issue-tracker.md` — and a spec is broken into tickets with the
mattpocock `to-tickets` skill. Nothing in this directory is live.

The files are kept as the dated design history: the reasoning behind most
decisions is in them (and in `docs/adr/`).

- **`archive/`** — all 96 old plan and progress files, frozen. Paths, line
  numbers, suite counts and statuses inside them describe the run that wrote
  them, not the repository now; a `PROGRESS` file's `TODO`/`DONE` rows are a
  finished run's log, not a queue.
- **`data/`** — the inputs a person used in a plan's `[HUMAN-GATE]` try-out
  (`alpha_cd_5MTU.xyz` and its provenance). Not read by any test and not part
  of the package.

Do not add new plan files here. Open work belongs in a GitHub issue.
