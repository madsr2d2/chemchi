# Closed-shell ORCA levels — Progress

Plan: `docs/plans/PLAN_ORCAMON_CREST_ORCA_SPIN.md`. Branch `master` from `master` (`f9e1288`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| CS1 refuse open-shell ORCA levels; missing orca_cmd is an error | DONE | 9b61629 | 1 | reviewer PASS: test_monitor 527/0, test_orcamon 872/0; no deviations |
| CS2 README and skill: closed-shell only | DONE | bb64ffb | 1 | reviewer PASS: test_monitor 527/0, test_orcamon 872/0; no deviations |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 527 | 871 |
| CS1 | 527 | 872 |
| CS2 | 527 | 872 |

## Gates

## Deviations (plan said → evidence → what was done)

## Untested assumptions

## Log

- 2026-10-07T12:38Z CS1 DONE (9b61629), reviewer PASS at round 1: test_monitor 527 pass / 0 failure(s), test_orcamon 872 pass / 0 failure(s), smoke check `*xyz 0 1  # charge and multiplicity (2S+1)` / `open-shell derive exit 2` / `guard not called`.
- 2026-10-07T12:44Z CS2 DONE (bb64ffb), reviewer PASS at round 1: test_monitor 527 pass / 0 failure(s), test_orcamon 872 pass / 0 failure(s); grep -c "closed-shell" = 1 in README.md and 1 in src/orcamon/skill/crest.md.

## Backlog

- The older `docs/plans/PLAN_ORCAMON_CREST_ORCA.md` D10 still says a missing `orca_cmd` is a warning; it is superseded by D2 of this plan.
- README.md ~828 still says CREST "takes the charge and multiplicity from the level"; consider rewording for consistency with the new closed-shell-only sentence.
