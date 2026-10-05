# orcamon — build a molecule from picked atoms — Progress

Plan: `docs/plans/PLAN_ORCAMON_BUILD.md`. Branch `master` from `master` (`caa8bd1`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| BD1 the build extra | DONE | 800583f | 1 | test_monitor 490/0, test_orcamon 730/0; deviation accepted: `rdkit.__version__` prints `2026.03.6` (same 2026.3.6 wheel), criterion `startswith("20")` holds |
| BD2 orcamon new | TODO | | | |
| BD3 the build algorithm | TODO | | | |
| BD4 orcamon build | TODO | | | |
| BD5 view's as build | TODO | | | |
| BD6 xtb optimisation geometries | TODO | | | |
| BD7 ring shapes in connectivity | TODO | | | |
| BD8 README and skill | TODO | | | |
| BD9 the person builds it | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 490 pass, 0 failure(s) | 729 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-05T14:31Z — BD1 DONE at 800583f. test_monitor 490 pass/0 failure, test_orcamon 730 pass/0 failure (reviewer PASS, round 1).

## Backlog

- `.gitignore` line 2 (`build/`) ignores `src/orcamon/build/`; BD1's `__init__.py` needed `git add -f`, and later new files (e.g. `core.py`) will too until the pattern is anchored to the root as `/build/`.
- `src/orcamon/build/__init__.py`'s docstring refers to `core.py` and numpy before they exist (forward-looking text).
- The stdlib-only probe in `tests/test_orcamon.py` walks only `orcamon.core` and `orcamon.cli`, not `orcamon.build`.
