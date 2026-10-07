# geometry sources — Progress

Plan: `docs/plans/PLAN_ORCAMON_GEOMETRY_SOURCES.md`. Branch `master` from `master` (`1c1077b`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| GS1 parser reads ORCA-DOCKER's saved-to lines | DONE | fe856f4 | 1 | reviewer PASS; monitor 530/0, orcamon 872/0; no deviations accepted |
| GS2 docker pair drawn and counted | DONE | f456f99 | 1 | reviewer PASS; monitor 530/0, orcamon 875/0; no deviations accepted |
| GS3 Job knows a subsystem geometry, geometry_shown uses the whole | DONE | c775d75 | 1 | reviewer PASS; monitor 535/0, orcamon 875/0; no deviations accepted |
| GS4 CLI commands resolve the whole system, connectivity keeps printed | DONE | 893447b | 1 | reviewer PASS; monitor 535/0, orcamon 881/0; no deviations accepted |
| GS5 TUI title says subsystem only | TODO | | | |
| GS6 skill, README and eval describe the geometry | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 527 | 872 |
| GS1 | 530 | 872 |
| GS2 | 530 | 875 |
| GS3 | 535 | 875 |
| GS4 | 535 | 881 |
| GS5 | 535 | 882 |
| GS6 | 535 | 882 |

## Gates

## Deviations (plan said → evidence → what was done)

## Untested assumptions

## Log

- 2026-10-07T165637Z GS1 DONE (fe856f4): widened `_RESULT_FILE_RE` to ORCA-DOCKER's preoptimized/optimized/Docked `saved to` forms (colon optional, last line wins), added two `MARKER_CASES` (43 total), added `test_the_last_result_file_orca_names_wins`. Reviewer PASS, round 1; monitor 530 pass/0 fail, orcamon 872 pass/0 fail.
- 2026-10-07T170300Z GS2 DONE (f456f99): added `_docker_job` fixture and `test_a_docker_job_shows_the_docked_complex` proving `geom`, `show` and `geom --json` use `job.docker.xyz` (6 atoms). Reviewer PASS, round 1 (mutation check: all 3 checks fail before GS1); monitor 530 pass/0 fail, orcamon 875 pass/0 fail.
- 2026-10-07T171715Z GS3 DONE (c775d75): added `_input_xyz_count`, `_whole_system_size` and `geometry_is_partial` to `Job`; `_update_file_geometry` reads the input on a partial job; `geometry_shown` returns the labelled whole system for a partial job. `_multilayer_job` fixture and `test_a_subsystem_geometry_is_shown_as_the_whole_system` added. Reviewer PASS, round 1; monitor 535 pass/0 fail, orcamon 875 pass/0 fail.
- 2026-10-07T172353Z GS4 DONE (893447b): `_requested_point` gains `whole_system=True` and returns the whole system for a partial job; both `cmd_connectivity` callers pass `whole_system=False`; `cmd_snapshot` uses the partial fallback. `test_a_multilayer_job_uses_the_whole_system` added (geom, --region qm, --cycle 0, measure, connectivity, snapshot). Reviewer PASS, round 1; monitor 535 pass/0 fail, orcamon 881 pass/0 fail.

## Backlog

- `docs/plans/PLAN_ORCAMON_VIBRATIONS.md:229` still carries the old "only ever set when the log printed nothing" wording (historical plan; low value). (GS3 reviewer)
