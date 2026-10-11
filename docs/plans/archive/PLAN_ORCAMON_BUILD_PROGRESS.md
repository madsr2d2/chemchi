# orcamon — build a molecule from picked atoms — Progress

Plan: `docs/plans/PLAN_ORCAMON_BUILD.md`. Branch `master` from `master` (`caa8bd1`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| BD1 the build extra | DONE | 800583f | 1 | test_monitor 490/0, test_orcamon 730/0; deviation accepted: `rdkit.__version__` prints `2026.03.6` (same 2026.3.6 wheel), criterion `startswith("20")` holds |
| BD2 orcamon new | DONE | 3977ae7 | 1 | test_monitor 490/0, test_orcamon 737/0; deviation accepted: minimal `SKILL.md` prose naming `orcamon new` (not in BD2 Files) so `test_the_skill_names_every_command` passes |
| BD3 the build algorithm | DONE | e52e6c3 | 1 | test_monitor 490/0, test_orcamon 745/0; deviation accepted: product SMILES is `O=C1COC(=O)[C@@H]2CCC[C@@H](C2)C(=O)OC1` (plan's `[C@H]` string is a chiral diastereomer; source is meso); compared flat per the "If unsure" clause |
| BD4 orcamon build | DONE | 191e6e8 | 1 | test_monitor 490/0, test_orcamon 752/0; deviation accepted: minimal `SKILL.md` prose naming `orcamon build` (as BD2 did for `new`), expanded in BD8 |
| BD5 view's as build | DONE | 2c5d047 | 1 | test_monitor 490/0, test_orcamon 755/0; no deviations |
| BD6 xtb optimisation geometries | DONE | 4a85d65 | 1 | test_monitor 490/0, test_orcamon 758/0; no deviations |
| BD7 ring shapes in connectivity | DONE | 54bafba | 1 | test_monitor 493/0, test_orcamon 760/0; no deviations |
| BD8 README and skill | DONE | db210ba | 1 | test_monitor 493/0, test_orcamon 762/0; no deviations (top-level `--help` paste also refreshed) |
| BD9 the person builds it | DONE | 63d1b42 | 1 | gate answers recorded in `## Gates`: yes / yes / not run / nothing; builds nothing, sole file change the progress file; reviewer PASS |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 490 pass, 0 failure(s) | 729 pass, 0 failure(s) |

## Gates

BD9 gate, answered 2026-10-05 (the user's words verbatim):

1. Was picking the two atoms and handing over to the agent natural? — "yes"
2. Does the built bridge look right in the TUI? — "yes"
3. After a relaxation, did `connectivity` report what you expected? — "not run"
4. Anything else? — nothing (no other item was given)

Context: the try-out was run on `docs/plans/data/alpha_cd_5MTU.xyz` (`orcamon new` into a scratch directory, atoms 5 and 38 picked in the TUI, and the published `as build` line with `[*:1]C(=O)OCC(=O)COC(=O)[*:2]`); the bridged draft was inspected and judged right. No relaxation was started, which the gate allows ("yes, or not run"). Question 4 was not answered, so its default ("nothing") stands. No non-default answer to add to the Backlog.

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-05T14:31Z — BD1 DONE at 800583f. test_monitor 490 pass/0 failure, test_orcamon 730 pass/0 failure (reviewer PASS, round 1).
- 2026-10-05T14:39Z — BD2 DONE at 3977ae7. test_monitor 490 pass/0 failure, test_orcamon 737 pass/0 failure (reviewer PASS, round 1).
- 2026-10-05T14:53Z — BD3 DONE at e52e6c3. test_monitor 490 pass/0 failure, test_orcamon 745 pass/0 failure (reviewer PASS, round 1; SMILES stereo deviation accepted).
- 2026-10-05T15:11Z — BD4 DONE at 191e6e8. test_monitor 490 pass/0 failure, test_orcamon 752 pass/0 failure (reviewer PASS, round 1).
- 2026-10-05T15:17Z — BD5 DONE at 2c5d047. test_monitor 490 pass/0 failure, test_orcamon 755 pass/0 failure (reviewer PASS, round 1).
- 2026-10-05T15:25Z — BD6 DONE at 4a85d65. test_monitor 490 pass/0 failure, test_orcamon 758 pass/0 failure (reviewer PASS, round 1).
- 2026-10-05T15:33Z — BD7 DONE at 54bafba. test_monitor 493 pass/0 failure, test_orcamon 760 pass/0 failure (reviewer PASS, round 1).
- 2026-10-05T15:41Z — BD8 DONE at db210ba. test_monitor 493 pass/0 failure, test_orcamon 762 pass/0 failure (reviewer PASS, round 1).
- 2026-10-05T18:09Z — BD9 DONE at 63d1b42 (gate answers in `## Gates`; builds nothing). Reviewer PASS, round 1. Suite unchanged at test_monitor 493/0, test_orcamon 762/0.

## Backlog

- `.gitignore` line 2 (`build/`) ignores `src/orcamon/build/`; BD1's `__init__.py` needed `git add -f`, and later new files (e.g. `core.py`) will too until the pattern is anchored to the root as `/build/`.
- `src/orcamon/build/__init__.py`'s docstring refers to `core.py` and numpy before they exist (forward-looking text).
- The stdlib-only probe in `tests/test_orcamon.py` walks only `orcamon.core` and `orcamon.cli`, not `orcamon.build`.
- `new` is not in `REMOTE_REFUSED`, so `orcamon new --root HOST:PATH …` would write into the local mirror instead of refusing as `derive`/`edit` do.
- `read_molfile` accepts an atom line shorter than 34 columns and yields an empty element string instead of None.
- Added commit lines carry a `Co-Authored-By: DeepSeek` trailer.
- § Facts' expected BRIDGE SMILES should be corrected to `O=C1COC(=O)[C@@H]2CCC[C@@H](C2)C(=O)OC1`; BD4/BD9 text may also quote it.
- BD3's test uses `smiles == expected or flat == flat_expected`, making the stereo-aware comparison redundant; a stricter check would assert the meso SMILES or the InChI stereo layer `t7-,8+`.
- No test exercises `write_draft(charge=…)` with a charge different from the source's; BD4 covers only 0 -> 0.
- `except ImportError` around `from ..build import core` would also report "needs RDKit" for an unrelated ImportError inside the build package (the plan prescribes this form).
- BD5's `as_build` guard repeats the in-range check from the `as_edit` guard; a shared local would remove the duplication.
- `core/rings.py` imports the private `_dihedral_degrees` from `geometry` (same style as `edit.py`); a public name could be considered later.
- `test_the_docs_describe_building` checks only substrings; a stale pasted README `--help` block would not be caught by a test (BD8's reviewer verified the pastes by hand). A test comparing the README help blocks to the live parser output could be added later.
- BD9's relaxation was not run (Q3 "not run"), so the chair / no-bond-change behaviour of the bridged α-cyclodextrin after `! XTB Opt` is unverified by a person.
