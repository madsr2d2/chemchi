# friction fixes — Progress

Plan: `docs/plans/PLAN_ORCAMON_FRICTION_FIXES.md`. Branch `master` from `master` (`d630abe`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| FF1 parser reads the DOCKER pose file and lowest IE | DONE | cac9924 | 1 | test_monitor 537 pass / 0 failure; test_orcamon 882 pass / 0 failure; diff only parser.py, validate.py, test_monitor.py |
| FF2 a DOCKER pose set is a path | TODO | | | |
| FF3 --point help, refusal and README | TODO | | | |
| FF4 TUI charts DOCKER poses | TODO | | | |
| FF5 wait timeout says what moved | TODO | | | |
| FF6 scan energies names the largest step change | TODO | | | |
| FF7 skill waiting advice and method names | TODO | | | |
| FF8 skill: ORCA modules, DOCKER poses, scan jumps | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 535 | 882 |
| FF1 | 537 | 882 |
| FF2 | 537 | 886 |
| FF3 | 537 | 887 |
| FF4 | 537 | 889 |
| FF5 | 537 | 894 |
| FF6 | 537 | 895 |
| FF7 | 537 | 895 |
| FF8 | 537 | 895 |

## Gates

## Deviations (plan said → evidence → what was done)

## Untested assumptions

- FF1: Real ORCA output prints the lowest-energy line with one space, as in the plan's § Facts: `LOWEST INTERACTION ENERGY: -14.621521 kcal/mol (structure 1)`. The new test feeds that form. The regex tolerates both one and two spaces after the colon, and the `MARKER_CASES` entry covers the two-space form.

## Log

- 2026-10-07T19:09:37+00:00 FF1 DONE (cac9924), round 1, reviewer PASS: test_monitor.py 537 pass / 0 failure(s), test_orcamon.py 882 pass / 0 failure(s).

## Backlog
