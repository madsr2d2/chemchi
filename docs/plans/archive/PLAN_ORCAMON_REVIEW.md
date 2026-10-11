# orcamon — review fixes, CREST input files, the skill split (RV1–RV17)

**Written:** 2026-10-06. **Verified against:** `master` at `e6bd549`. Both suites were run there: 493 and 793 passes, 0 failures. These were read at that commit:
- `tui/app.py` (`compose`, `on_mount`, `_synced`, `_layer_qm`, `TextGeometry.show_job`, `_render_detail`, `_show_text`, `themed`);
- `core/report.py` (`JobReport`, `build_report`, `summary_lines`, `_steps_lines`);
- `core/job.py` (`Job.__init__`, `refresh`, `_read_input`, `file`, `_attach_xtb_frames`);
- `core/orca_input.py` (`JobInput`, `named_atom_groups`, `qm_atoms`);
- `core/inputcheck.py` (the QM boundary checks);
- `core/inventory.py`;
- `core/commandjob.py`;
- `core/crestlog.py`;
- `core/discovery.py` (the job-file loop);
- `core/paths.py` (`_ensemble_path`, `path_summary`);
- `core/runner.py` (`start_program`, `program_pids`);
- `cli/__init__.py` (`_join_program_args`, the `derive` parser);
- `cli/commands.py` (`cmd_conv`, `_derive_command_job`, `cmd_check`, `cmd_run`, `cmd_input`, `cmd_snapshot`);
- `cli/skill.py`;
- `src/orcamon/SKILL.md`;
- the tests named in each task.

The CREST facts were measured with the real CREST on methanol, water and butane in a scratch directory on 2026-10-06. The binary is `~/crest-3.0.2/crest`, commit `cfdc301`: the head of CREST's `master`, built 2026-06-16. It prints "Version 3.0.2", and no newer release exists.
**Branch:** `master` (the agents commit straight to `master`, per `CLAUDE.md`).
**Progress file:** `docs/plans/PLAN_ORCAMON_REVIEW_PROGRESS.md` (template at the end).

This plan does three things, in this order:
- **Phase 1** fixes what the review found in the TUI and the commands: the dead header bar, input-only jobs drawn without their QM region, a summary pane that leaves out the input, and unhelpful text in `check`, `conv` and `files`.
- **Phase 2** makes a CREST job a CREST input file. Today a CREST job is one command line in `job.crest`. After this phase it is `job.toml`, a CREST TOML input that CREST copies into its own log, so the log alone says what ran. orcamon writes it from a template per runtype, checks it, runs it, and reads the result. orcamon no longer writes xtb jobs: CREST's own `ancopt` optimizes with the same GFN methods.
- **Phase 3** splits the agent skill to follow Anthropic's skill-authoring guidance. SKILL.md becomes short, with a contents list; topic files sit one level below it; and the generated command reference becomes its own file.

**The goal a deviation must still meet:**
- every value orcamon writes into a CREST input comes from the source job, from the person's flags, or from a default written in § Decisions, never from a guess;
- no test or agent ever starts the real ORCA, CREST or xtb;
- every existing command, JSON key set and test behaves as before, except what a task names;
- the core and the CLI stay standard library only.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself (rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer, edits | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py 2>&1 \| tail -1` | `0 failure(s)` (493 passes) | ~5 s |
| CLI, TUI, skill | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py 2>&1 \| tail -1` | `0 failure(s)` (793 passes) | ~2.5 min |
| pass count | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py 2>&1 \| grep -c '^  pass'` (same for `test_monitor.py`) | 793 (493) | as above |

Notes:
- `test_orcamon.py` takes longer than opencode's default two-minute bash timeout. Give that call a 600000 ms timeout.
- Every task runs both suites. The count after a task is the count before it plus the checks the task adds, minus the ones it names as removed.
- A manual run of `orcamon` (not the suites) sets `XDG_CACHE_HOME`, `XDG_STATE_HOME` and `XDG_CONFIG_HOME` to fresh directories under `/tmp`, as `CLAUDE.md` requires.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a test the task does not name under "Named test changes" fails, and fixing it would need its assertion changed;
- a fact in § Facts is wrong in a way that changes a task's design. A line number that moved is not that: find the code by its name;
- a task would need behaviour of the real CREST that § Facts does not record;
- making a task work would change `REPORT_SCHEMA`, or an existing JSON document's key set that the task does not name.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never touch `e2e_acd/`. It is the person's own run directory, a real CREST run is going there, and it is excluded from git for this run (§ Decisions D16).
- Never start the real ORCA, CREST or xtb, and never signal a process a test did not start. Tests use the stand-ins in `tests/test_orcamon.py` (`_fake_orca`, `_fake_program`).
- Never push, and never edit a file under `docs/plans/` other than the progress file.
- Never define the same top-level name in both test files. A fixture both need lives in `test_monitor.py`, and `test_orcamon.py` imports it.
- Never put an `orcamon …` line inside a fenced block in a skill file unless it runs as written against the test tree. `test_the_skill_examples_run` executes every such line.

## Scope

**In scope:** RV1–RV17 below.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | The header bar goes. The text it carried (the root, or the mirror's sync state) moves to the jobs pane's bottom border. `app.sub_title` keeps holding the same text, so code and tests that read it keep working. | user (remove), planner (where it goes), 2026-10-06 |
| D2 | A job whose output has not printed its QM atoms is drawn with the QM region its input names: the last `QMAtoms` group of a multilayer input. A third ONIOM layer (`QM2Atoms`) and active/frozen atoms are not drawn in this plan. | user, 2026-10-06 |
| D3 | The summary pane adds a `regions` row for every multilayer job. A job that has not run also gets `frozen`, `coords` and `procs` (or `threads`) rows. This is the input information the person asked to see. | planner, 2026-10-06 |
| D4 | Several bonds to hydrogen crossing the QM boundary make ONE `qm_boundary_h` warning listing them. One bond keeps today's exact message. | planner, 2026-10-06 |
| D5 | `requires-python` goes to `>=3.11`, so the core can use `tomllib`. | user, 2026-10-06 |
| D6 | A CREST job file is `<stem>.toml`: a TOML file with a string `input` key and a `runtype` or `calculation` key. It is the run's command `crest <stem>.toml`. `.crest` and `.xtb` one-line job files that already exist are still read, checked, run and stopped as today. | planner, 2026-10-06 |
| D7 | orcamon writes no xtb jobs any more: `derive --xtb` goes. xtb runs are still found and read. | user, 2026-10-06 |
| D8 | `derive --crest RUNTYPE` writes one of eight runtypes: `imtd-gc`, `nci-mtd`, `entropy`, `protonate`, `deprotonate`, `tautomerize`, `ancopt`, `dynamics`. These are the CREST-only methods plus the optimization that replaces xtb's. No ORCA level, no MLIP, no QCG, no ensemble runtypes. | user (CREST-only methods, no ORCA through CREST), planner (the list), 2026-10-06 |
| D9 | `derive --crest` needs `--method` (`gfn2`, `gfn1`, `gfn0` or `gfnff`): the person chooses it, as before. `--solvent NAME` writes `alpb = "NAME"`. `--threads` defaults to this machine's CPU count. `--charge`/`--mult` override the source's. `dynamics` needs `--md-length PS` and takes `--md-temp K` (default 298.15). Every other CREST setting is CREST's own default, and the person edits `job.toml` for more. | planner, 2026-10-06 |
| D10 | `--hold SPEC` writes `job.xcontrol` as today (`$constrain` with `reference=job.xyz`), named by `constraints = "job.xcontrol"` in the TOML. `$metadyn` over the other atoms is written for `imtd-gc`, `nci-mtd` and `entropy` only. `--hold` is refused for `protonate`, `deprotonate` and `tautomerize`. | planner, 2026-10-06 |
| D11 | A TOML-driven CREST run's identity comes from the TOML CREST copied into its log. With no log yet, it comes from the file on disk. | planner, 2026-10-06 |
| D12 | `check` refuses a CREST level that calls ORCA (`method = "orca"`, or an `orca_cmd`/`orca_input`/`orca_template` key): orcamon runs ORCA jobs itself. | user, 2026-10-06 |
| D13 | The skill becomes a directory: `SKILL.md` (at most 300 lines, with a contents list); topic files `monitoring.md`, `new-jobs.md`, `editing.md`, `building.md` and `crest.md`; and the generated `reference.md`. Every one of them is linked from SKILL.md, no topic file links another, and each file over 100 lines opens with `## Contents`. `orcamon skill` prints SKILL.md, `orcamon skill --file NAME` prints one file, and `install` writes them all. | user (follow the guidance), planner (layout), 2026-10-06 |
| D14 | Hand-written skill text is MOVED into the topic files, not rewritten. New prose is limited to the text this plan gives word for word. | planner, 2026-10-06 |
| D15 | Skill evaluations are written as scenario files in `docs/skill-evals/` and are not run in this plan. | planner, 2026-10-06 |
| D16 | `e2e_acd/` (untracked, the person's runs) is listed in `.git/info/exclude` for this run. The person removes that line afterwards. | user, 2026-10-06 |

## Facts (verified 2026-10-06)

### Environment

- Python: `/home/madsr2d2/dev/orcamon/.venv/bin/python` is Python 3.12. `pyproject.toml` has `requires-python = ">=3.10"` and `[tool.setuptools.package-data] orcamon = ["SKILL.md"]`.
- README line 38 reads `Python 3.10 or later.`
- Commit messages follow `feat: …`, `fix: …`, `docs: …` (see `git log`).

### TUI header

- `tui/app.py:23` imports `Header`; `compose` (line 2564) yields `Header()` first; the CSS has `Screen.maximized Header { display: none; }` (line 2426).
- The header's left-hand ⭘ is Textual's command-palette button. The palette has been off since `ENABLE_COMMAND_PALETTE = False` (line 2448).
- `sub_title` is set in `on_mount` (lines 2614, 2619) and in `_synced` (lines 2965, 2969).
- Tests that read it:
  - `test_orcamon.py:2244` (`app.title == "orcamon" and app.sub_title == str(app.root)`);
  - `test_orcamon.py:8188` (`app.sub_title.startswith(f"fakehost:{t.root} · synced ")`).
- The jobs pane is `JobTree(id="job_table")`; its `border_title` is set to `"jobs"` in `on_mount`.
- README line 289 says "the header says when it last synced, or why it could not."

### QM region

- `JobState.qm_atom_indices: set | None` holds ORCA's 0-based numbers from the output.
- `JobInput.region_groups` is a list of `(name, atoms)` with names `QMAtoms`, `ActiveAtoms`, `Hybrid_Hess`, `TS_Active_Atoms` and 0-based atoms, in file order. ORCA keeps the last group of a repeated name.
- `JobInput.multilayer` is True when the input has `%qmmm`.
- The pane's QM set comes from `RotatableGeometryImage._layer_qm` (`app.py:791`), which returns `job.state.qm_atom_indices`.
- `TextGeometry.show_job` (`app.py:1859`) compares `qm is not self._qm` BY IDENTITY to decide on a redraw. A QM set must therefore be the same object between refreshes while it has not changed.
- `cmd_snapshot` (`commands.py:2334`) uses `state.qm_atom_indices`.
- `build_report` sets `n_qm_atoms=len(state.qm_atom_indices) if state.qm_atom_indices else None`.
- Measured on the fixture `DIMER_QMXTB_INP` (§ Conventions):
  - `orcamon input` prints `regions    QMAtoms 3 · ActiveAtoms 6`;
  - `region_groups == [('QMAtoms', [0, 1, 2]), ('ActiveAtoms', [0, 1, 2, 3, 4, 5])]`;
  - `constraints == [[3], [4, 5]]`;
  - `state.qm_atom_indices is None`;
  - `system_atoms() == 6`;
  - the summary today is:
    ```
    status   not run · -
    run      Opt
    level    QM/XTB · B97-3c
    system   6 atoms · charge 0 · singlet
    QM       charge 0 · singlet
    ```

### Summary pane

- `summary_lines(report)` returns `Line = (key, [(text, style), ...])`.
- A labelled row's first segment is `(f"{label:<9}", None)`, and its key is the label.
- Rows keyed `"flag"` and `"crash"` have no label segment.
- `_render_detail` shows it with `self._show_text(summary, themed_markup(render_summary_markup(...), theme_palette(self)))`. `_show_text` skips the update when the text equals the last one.
- `themed(style, palette)` maps a style string to theme colours.
- A Textual `Static` wraps a long row back to column 0, under the label (seen in a headless render at width 34).
- On a live CREST run, the `path` row (`CREST      ensemble optimization`) and the `progress` row (`ensemble optimization`) repeat each other.

### check, conv, files

- `inputcheck.check_input` appends one `Finding("qm_boundary_h", f"QM atom {q} {el} is {d:.2f} Å from environment atom {e} {el}: a bond to hydrogen crosses the QM boundary")` per bonded pair (around line 160).
  - A 126-atom input with `QMAtoms {0:20}` printed 19 of them.
  - `test_orcamon.py:6386` asserts the one-pair message `QM atom 0 O is 0.96 Å from environment atom 2 H: a bond to hydrogen crosses the QM boundary`.
  - `test_orcamon.py:6499` asserts a `qm_boundary_h` code is present.
- `cmd_conv` (`commands.py:470`) prints `render_steps_plain(rows)`. With no rows that is `no geometry convergence data yet`, even for a finished xtb optimization: xtb prints no ORCA criteria. `orcamon energies` on the same job prints its per-cycle energies.
- `core/inventory.py` `_FAMILIES` is, in order: displaced, cosmo, gbw, tmp, hessian, log (`\.out(?:\.[0-9]+)?$`), input (`\.inp$`); everything else is `other`. `orcamon files` on a CREST run put 50.9 MB (its `crest_dynamics.trj`) under `other`.
- `SCRATCH_FAMILIES = ("displaced", "cosmo", "gbw", "tmp")`, and only those are removed by `clean --scratch`.

### CREST, measured with the real binary

- **Invocation.** `crest job.toml` runs the TOML file. The log's `Command line input:` block then reads ` $ /path/to/crest job.toml`.
- **The echoed input.** Right after `reading job.toml`, the log prints a line of 80 `*`, then `* INPUT FILE job.toml content (without comments):`, another line of 80 `*`, one line per TOML line prefixed by `* `, and a closing line of 80 `*`. With the `* ` prefix stripped, those lines parse with `tomllib` to the same values. CREST re-prints floats with ten decimals (`length_ps = 1.0000000000`), and comments are gone.
- **Methods.** Energies come from CREST's built-in library: the log says `xTB calculation via tblite lib`. No xtb binary is needed.
- **Accepted runtypes.** CREST accepted and finished all of these on methanol with `method = "gfnff"`, writing these files:

| runtype | result files |
|---|---|
| `sp` | (none) |
| `ancopt` | `crestopt.log`, `crestopt.xyz` |
| `numhess` | `numhess1`, `vibspectrum1`, `g98.out` |
| `dynamics` | `crest_dynamics.trj`, `crest_0.mdrestart` |
| `imtd-gc` | `crest_conformers.xyz`, `crest_best.xyz`, `crest.energies`, `crest_rotamers.xyz` |
| `nci-mtd` | as `imtd-gc` |
| `entropy` | as `imtd-gc`, plus `crest_entropy_rotamer_*.xyz` |
| `protonate` | `protonated.xyz` |
| `deprotonate` | `deprotonated.xyz` |
| `tautomerize` | `tautomers.xyz` |
| `screen_ensemble` | `crest_ensemble.xyz` |
| `ancopt_ensemble` | `crest_ensemble.xyz` |

- **Refused runtypes.** `runtype = "cregen"` and `runtype = "qcg"` print `unrecognized ARGUMENT : cregen` and `CREST terminated due to invalid configuration.`, and exit 20.
- **No runtype.** A TOML without `runtype` runs iMTD-GC.
- **Master's full runtype list** (`src/parsing/parse_maindata.f90` at `cfdc301`), with aliases on one line:
  - `none`; `playground`, `test`;
  - `singlepoint`, `sp`; `numgrad`;
  - `ancopt`, `optimize`, `ohess`;
  - `ancopt_ensemble`, `optimize_ensemble`, `mdopt`;
  - `screen_ensemble`, `screen`;
  - `ensemble_singlepoints`, `ensemblesp`, `mdsp`;
  - `md`, `mtd`, `metadynamics`, `dynamics`;
  - `scan`; `search_1`; `mecp`, `mecp_search`;
  - `imtd-gc`; `nci-mtd`, `nci`; `entropy`, `imtd-smtd`;
  - `numhess`, `numerical hessian`; `rigidconf`;
  - `protonate`; `deprotonate`; `tautomerize`.
- **Keys CREST applied.** `threads`, `constraints = "job.xcontrol"`, `[calculation] optlev`, `freeze = "1,2"` (1-based atom list), and in `[[calculation.level]]`: `method`, `chrg`, `uhf`, `alpb = "water"`. A UTF-8 `·` in a `#` comment is fine. With no `threads` the log says `# threads = 1`.
- **`--hold` carries over.** `constraints = "job.xcontrol"` holding a `$constrain atoms: 1-2,5-7 / force constant=0.5 / reference=job.xyz` plus `$metadyn atoms: 3-4,8-14` was read and applied in an `imtd-gc` run on butane. The log echoes `<job.xcontrol> file present.`
- **The bond-constraint trap.** `[[calculation.constraint]] type='bond' atoms=[1,2] val=1.30` constrained the bond to 0.688 Å: the value is read in Bohr. orcamon never writes that block.
- **The dynamics template ran** (methanol, GFN-FF, 1 ps):
  ```
  [dynamics]
  length_ps = 1.0
  tstep = 2.0
  dump = 100.0
  temp = 298.15
  shake = 2
  ```
- **The `ancopt` log** (no other runtype prints these lines):
  - `          │   max. optcycles                   200          │`;
  - for each cycle, a box whose middle line is `│                                 CYCLE    N                                 │`, followed by ` * total energy  :   -13.6548632 Eh     change ΔE …`;
  - `   *** GEOMETRY OPTIMIZATION CONVERGED AFTER 6 ITERATIONS ***`;
  - `> Optimized geometry written to crestopt.xyz`;
  - `CYCLE    0` is the starting point and repeats cycle 1's energy.
  - `crestopt.log` holds one XYZ frame per cycle 1..N, with comment ` Etot=   <energy>`: frame c-1 is cycle c. This is xtb's own rule (`Job._attach_xtb_frames`).
  - In the measured run, cycles 1-6 had energies -13.6548632, -13.6623109, -13.6632798, -13.6633057, -13.6633081, -13.6633083, and there were 6 frames.
- **The entropy result:**
  ```
   |      FINAL MOLECULAR ENTROPY AT T= 298.15 K      |
       Sconf   =          0.000000
     + δSrrho  =          0.000000
   = S(total)  =          0.000000  (cal mol⁻¹ K⁻¹)
  ```
- **Screen result files** have comment lines like `  -8.2566672299999997        1.0000000000000000` (energy first). `crest_conformers.xyz` comments are like `         -0.76091655`.
- **Status lines.** A normal end prints ` CREST terminated normally.`. A refused configuration prints ` CREST terminated due to invalid configuration.`, which `crestlog._FAILURE_RE` already matches, so the job reads `failed`.

### orcamon's xtb/CREST code today

- **Job files** (`core/commandjob.py`):
  - `JOB_FILE_SUFFIXES = {".xtb": "xtb", ".crest": "crest"}`.
  - `job_file(directory, stem, program)` returns `directory / f"{stem}.{program}"`.
  - `read_job_file(path, program)` returns the one command line as argv, or None.
  - `check_command_job(job) -> InputCheck` checks a job file.
  - `write_command_job(...)` writes `job.<program>`, `job.xyz` and `job.xcontrol`.
  - `xtb_ranges(atoms)` formats 1-based ranges (`1-16,20`).
- **Who calls them:**
  - `discovery.py:310-325` adds a job per job file whose `tokens[1]` exists in the directory;
  - `resolve.py:68` maps a job file's suffix to its program;
  - `job.py:83-93` (`Job.file`) and `job.py:111-125` (`refresh` builds the identity from the job file through `crest_input`/`xtb_input`);
  - `commands.py:1260` `_derive_command_job` (`derive --xtb/--crest`);
  - `commands.py:1709` `cmd_check`, which calls `check_command_job` when `job_file(...)` exists;
  - `commands.py:1869-1880` `cmd_run` refuses with `f"{job.label} has no {stem}.{program} job file: write one with orcamon derive --{program}"` and starts `runner.start_program(binary, dir, stem, tokens, settle)`, which runs `[binary, *tokens[1:]]`;
  - `cmd_stop` finds `runner.program_pids(dir, program, tokens[1])`, which matches the program name, the cwd and that argument.
- **`cli/__init__.py`.**
  - `_join_program_args` (lines 59-80) rewrites `--xtb VALUE`/`--crest VALUE` into `--xtb=VALUE` for every command.
  - The `derive` parser has a mutually exclusive `--xtb ARGS`/`--crest ARGS` and `--hold SPEC`/`--hold-force K` (lines 288-299).
  - `run` has `--xtb PATH`/`--crest PATH` for the binaries (lines 380-383).
- **`core/crestlog.py`.**
  - `CrestState(JobState)` reads the command line, `Molecular charge`, MTD iterations, stages, `E lowest`, the conformer count, the runtime, and the end lines.
  - `crest_input(state) -> JobInput | None` builds the identity from the command line: method default `GFN2-xTB`, run types starting with `Conformers`.
  - A TOML run therefore reads today as `CREST · Conformers  GFN2-xTB` whatever it ran, and an `ancopt` run shows `no energies yet`.
  - `_SUCCESS_RE` sets `result_geometry_file = "crest_best.xyz"`.
- **`core/paths.py`.** `_ensemble_path(job)` reads `crest_conformers.xyz` (first float of each comment, dE from the lowest, labels `conformer N`) once the run ended normally. `path_summary(state)` returns `("ensemble   N conformers", "N conformers")` or the stage.
- **`core/cache.py`.** `_PARSER_SOURCES = ("parser.py", "xtblog.py", "crestlog.py")`. Their source hash keys the cache, so editing `crestlog.py` invalidates old entries by itself.
- **Tests that use what Phase 2 changes:**
  - `test_derive_writes_an_xtb_or_crest_job` (`test_orcamon.py:9750`);
  - `test_run_and_stop_an_xtb_or_crest_job` (9963), which writes its jobs with `derive --xtb`/`--crest "ARGS"`;
  - `test_ordinary_commands_answer_for_every_program` (8844; message at 8868);
  - the message at 10052;
  - `test_the_docs_describe_running_xtb_and_crest` (10063).
- **The CREST stand-in.** `_FAKE_CREST` echoes ` $ crest <its arguments>` after the banner and never prints an INPUT FILE block. A stand-in run of `job.toml` therefore has no echo, and its identity comes from the file.
- **Fixtures.** `test_monitor.py` has `DIOL_XYZ` (26 atoms, charge 0, singlet) and `WATER_XYZ`.

### The skill today

- `src/orcamon/SKILL.md`: a 448-line hand-written body.
- `orcamon skill` prints it plus the generated `skill.reference(parser)` (~360 lines), 808 lines in all.
- `skill install` writes that as one `.claude/skills/orcamon/SKILL.md`, stamped with `metadata: orcamon_version`.
- **`cli/skill.py` functions:** `body()` (reads the package file), `reference(parser)`, `full_text(parser) = body + reference`, `stamped(text)`, `target(args)`, `_install`, `_check`, `add_parser`.
- **Tests that read it:**
  - `test_the_skill_names_every_command` (`skill.body()`);
  - `test_the_skill_examples_run` (`skill.body()`);
  - `test_the_skill_reference_matches_the_parser` (`skill.reference`);
  - `test_skill_install_and_check` (one SKILL.md; `## Waiting` is edited to test `--check`);
  - `test_the_skill_is_general` (`skill.full_text`);
  - `test_the_docs_describe_running_xtb_and_crest` (`skill.full_text`).
- **Section headings and their lines** at `e6bd549`: `## Start here` 20, `## Status` 43, `## Attention flags` 70, `## Looking closer` 93, `## Waiting` 137, `## The log is for monitoring` 153, `## When the commands do not answer` 160, `## A new job from an existing one` 171, `## Changing a geometry` 250, `## Working beside a person` 350, `## Selecting atoms` 390, `## Other rules` 417.
- **The guidance followed** (platform.claude.com, "Skill authoring best practices"):
  - SKILL.md body under 500 lines;
  - references one level deep from SKILL.md;
  - files over 100 lines start with a table of contents, because Claude may preview a file with `head -100`;
  - the description is in the third person, says what the skill does and when to use it, and is at most 1024 characters;
  - the name is lowercase letters, digits and hyphens;
  - complex workflows are checklists;
  - there are at least three evaluations.

## Conventions

- Tests:
  - A new test is a top-level `def test_…()` that prints a one-line heading and calls `check(name, condition, detail)`.
  - It must be added to the explicit list at the bottom of its file, or it never runs.
  - Parser and core tests go in `test_monitor.py`; CLI, TUI and skill tests go in `test_orcamon.py`.
  - A TUI test uses `MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")` and `async with app.run_test(size=(…)) as pilot`, as the existing ones do.
- The fixture `DIMER_QMXTB_INP`, used by RV2 and RV3, goes in `test_monitor.py`:
  ```
  ! QM/XTB B97-3c Opt
  %pal nprocs 4 end
  %maxcore 2000
  %qmmm
    QMAtoms {0:2} end
    ActiveAtoms {0:5} end
    Charge_Total 0
    Mult_Total 1
  end
  %geom
    Constraints
      { C 3 C }
      { C 4:5 C }
    end
  end
  * xyz 0 1
  O 0.000 0.000 0.000
  H 0.757 0.586 0.000
  H -0.757 0.586 0.000
  O 0.000 0.000 3.000
  H 0.757 0.586 3.000
  H -0.757 0.586 3.000
  *
  ```
- Errors in the CLI are `UsageError(message)` (exit 2); a check error makes exit 1.
- Atom numbers: orcamon's flags and messages use ORCA's 0-based numbers; CREST's files use 1-based numbers (`xtb_ranges(i + 1 for i in …)`).
- No network in any task.

---

# Phase 1 — TUI and review fixes

### RV1 — Drop the header bar; the jobs pane carries the root and sync state

**Why:** the top line is Textual's `Header`. Its ⭘ button opened the command palette, which has been off since the `?` key panel replaced it. Its subtitle (the root, or a remote mirror's sync state) is the only thing it still says (§ Facts, TUI header).
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`, `README.md`.

**Do:**
1. In `tui/app.py`, remove `Header` from the `textual.widgets` import, the `yield Header()` line in `MonitorApp.compose`, and the CSS line `Screen.maximized Header { display: none; }`.
2. Add a `MonitorApp` method `_set_status_line(self, text: str) -> None` that sets `self.sub_title = text` and, when `#job_table` exists (catch `NoMatches`), its `border_subtitle = text`.
3. Replace the four `self.sub_title = …` assignments (in `on_mount` and `_synced`) with `self._set_status_line(…)` and the same text.
4. In `README.md`, change "the header says when it last synced, or why it could not." to "the jobs pane's bottom border says when it last synced, or why it could not."
5. Add `test_the_header_bar_is_gone` to `test_orcamon.py` and to its run list. Build a temporary root with one job (any existing fixture input) and start the app. Assert that `len(app.query("Header")) == 0`, and that `app.query_one("#job_table").border_subtitle == str(app.root)`.

**Named test changes:** none. `app.sub_title` still holds the same text.

**Acceptance:**
- `grep -n "Header" src/orcamon/tui/app.py` prints nothing.
- `test_the_header_bar_is_gone` passes both checks.
- Both suites: `0 failure(s)`, test_orcamon 795 passes (793 + 2), test_monitor 493.

### RV2 — Draw the QM region an input names before the output prints one

**Why:** an input-only multilayer job opens with see-through on, but no layer is drawn, because the pane reads only the output's QM atoms (§ Facts, QM region; D2).
**Depends on:** none.
**Files:** `src/orcamon/core/orca_input.py`, `src/orcamon/core/job.py`, `src/orcamon/core/report.py`, `src/orcamon/tui/app.py`, `src/orcamon/cli/commands.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. In `core/orca_input.py`, add `def input_qm_atoms(inp: JobInput | None) -> set | None`. It returns `set(atoms)` of the LAST `("QMAtoms", atoms)` in `inp.region_groups` when `inp` is not None, `inp.multilayer` is True and such a group exists; otherwise None.
2. In `core/job.py`, add `self.input_qm: set | None = None` to `Job.__init__`. In `_read_input`, set `self.input_qm = input_qm_atoms(self.input)` only in the two places that assign `self.input`: on a re-read and on an `OSError`. An unchanged input therefore keeps the same set object.
3. Add the method `Job.qm_region(self) -> set | None`, with the docstring "The QM region to draw: the output's QM atoms once it has printed them, else the QMAtoms the input names (D2)." It returns `self.state.qm_atom_indices` when that is truthy, else `self.input_qm`.
4. Use it in these places:
   - `RotatableGeometryImage._layer_qm`: the last line becomes `return job.qm_region() if job is not None else None`;
   - `TextGeometry.show_job`: `qm = job.qm_region() if job is not None else None`;
   - `cmd_snapshot`: `qm_atom_indices = job.qm_region()`;
   - `build_report`: `n_qm_atoms=len(job.qm_region()) if job.qm_region() else None`.

   Leave `_apply_mode`, `cmd_geom --region`, `cmd_edit` and `freqs --mode` on `state.qm_atom_indices`: they need the output.
5. Add the fixture `DIMER_QMXTB_INP` (§ Conventions) to `test_monitor.py`. Add `test_an_input_names_its_qm_region` there, and add it to the run list. Write the fixture as `job.inp` in a temporary directory, then build and refresh a Job the way `test_a_job_knows_its_program_and_log` does, refreshing with `Liveness(None, "mtime")`. Check:
   - `job.qm_region() == {0, 1, 2}`;
   - two refreshes return the SAME object (`is`);
   - `build_report(job).n_qm_atoms == 3`;
   - the same input with the `%qmmm … end` block removed gives `qm_region() is None`.
6. Add `test_the_pane_draws_an_input_qm_region` to `test_orcamon.py` and its run list. Start the app on a root holding the fixture job, and assert `app.query_one("#geometry")._layer_qm(job) == {0, 1, 2}` for that job.

**If unsure:** an existing test may assert `n_qm_atoms` is None for an input-only job whose input names `QMAtoms`. If so, stop and report it: D2 changes that value on purpose, and the planner must name the test.

**Named test changes:** none.

**Acceptance:**
- `test_an_input_names_its_qm_region`: 4 checks pass.
- `test_the_pane_draws_an_input_qm_region`: 1 check passes.
- Both suites: `0 failure(s)`, test_monitor 497 (493 + 4), test_orcamon 796 (795 + 1).

### RV3 — The summary pane shows what the input sets up

**Why:** for a job that has not run, the summary shows four rows; `orcamon input` knows the regions, frozen atoms, coordinates and resources (D3).
**Depends on:** RV2.
**Files:** `src/orcamon/core/report.py`, `tests/test_monitor.py`.

**Do:**
1. Add private fields to `JobReport` beside the other `_` fields, each `field(default=…, repr=False)`. They are not in the JSON, because `to_dict` drops `_` keys.
   - `_regions: list = field(default_factory=list, repr=False)`: `(name, count)` pairs;
   - `_frozen_atoms: int | None = None`;
   - `_coords: str | None = None`;
   - `_resources: str | None = None`.
2. In `build_report`, when `inp` is not None:
   - `_regions=[(name, len(atoms)) for name, atoms in (inp.region_groups or [])]` when `inp.multilayer`, else `[]`;
   - `_frozen_atoms=len({a for group in (inp.constraints or []) for a in group}) or None`;
   - `_coords=(inp.coords_kind or "") + (f" {inp.coords_file}" if inp.coords_file else "")`, stripped, or None when empty;
   - `_resources`:
     - for `state.program == "orca"`: `f"{inp.nprocs or 1} · {inp.maxcore_mb} MB/core"` when `maxcore_mb` is set, else `f"{inp.nprocs}"` when `nprocs` is set, else None;
     - for another program: `f"{inp.nprocs}"` when `nprocs` is set, else None.
3. In `summary_lines`, inside the branch where the input was read, right after the `QM` and layer rows, add these rows with the existing `row(label, segs)` helper:
   - `regions` with `" · ".join(f"{name} {count}" for name, count in report._regions)` when `_regions` is non-empty, for every status;
   - only when `status is Status.NOT_RUN`:
     - `frozen` with `f"{n} atom{'s' if n != 1 else ''}"` when `_frozen_atoms` is set;
     - `coords` with `_coords` when set;
     - `procs` (ORCA) or `threads` (any other program) with `_resources` when set.
4. Add `test_the_summary_shows_the_input` to `test_monitor.py` and its run list. Refresh the `DIMER_QMXTB_INP` job as in RV2, and assert that `render_summary_plain(build_report(job))` equals exactly:
   ```
   status   not run · -
   run      Opt
   level    QM/XTB · B97-3c
   system   6 atoms · charge 0 · singlet
   QM       3 atoms · charge 0 · singlet
   regions  QMAtoms 3 · ActiveAtoms 6
   frozen   3 atoms
   coords   xyz
   procs    4 · 2000 MB/core
   ```
   As a second check, the same job with an empty `job.out` beside it (the job is then not `not run`) has a `regions` row and no `frozen`, `coords` or `procs` row.

**If unsure:** if the second check's job reads `not run` with an empty output, write `job.out` holding one line instead (`O   R   C   A` is not needed). Report what status it read.

**Named test changes:** none. The JSON key set is unchanged, because the new fields start with `_`.

**Acceptance:**
- `test_the_summary_shows_the_input`: 2 checks pass.
- `test_report_keys_are_stable` passes unchanged.
- Both suites: `0 failure(s)`, test_monitor 499, test_orcamon 796.

### RV4 — Summary rows wrap under their value, and a CREST run's progress is said once

**Why:** a long summary row wraps back under its label in the narrow side pane ("system   130 atoms · charge 0 ·" / "singlet"). On a live CREST run, `path` and `progress` say the same thing (§ Facts, Summary pane).
**Depends on:** RV3.
**Files:** `src/orcamon/core/report.py`, `src/orcamon/tui/app.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. In `summary_lines`, skip the `progress` row when `report._path_progress` is not None and `report._path_progress in (report._path_summary or "")`.
2. In `tui/app.py`, add the module function `summary_renderable(lines, palette) -> rich.console.Group`. For each `(key, segs)`:
   - when `key` is `"flag"` or `"crash"`, the item is `Text.assemble(*[(t, themed(s, palette)) if s else t for t, s in segs])`;
   - otherwise it is a `Table.grid(padding=0)` with `add_column(width=9, no_wrap=True)` and `add_column(ratio=1)`, holding one row: `Text(segs[0][0].rstrip())` and `Text.assemble(…)` of `segs[1:]` as above.

   Return `Group(*items)`.
3. In `_render_detail`, replace the summary's `_show_text(…)` call. Compute `lines = summary_lines(build_report(job))` and `palette = theme_palette(self)`. Skip the update when `(render_plain-text of lines, tuple(sorted(palette.items())))` equals the last key stored in `self._rendered_text["summary"]`. Otherwise store the key and call `summary.update(summary_renderable(lines, palette))`.
   - Get the plain text from `report._plain(lines)`, imported under that name or wrapped in a public `plain_lines(lines)` in `report.py`.
   - The placeholder path (`job is None`) keeps `_show_text`.
4. Add `test_a_crest_run_says_its_progress_once` to `test_monitor.py` and its run list. Take a `JobReport` from a CREST state mid-run, or set `_path_summary="CREST      ensemble optimization"`, `_path_progress="ensemble optimization"` and `status="running"` on any report. Assert that `summary_lines` has a `path` row and no `progress` row.
5. Add `test_summary_rows_wrap_under_their_value` to `test_orcamon.py` and its run list. Render `summary_renderable(summary_lines(report), {})` for the RV3 dimer job with `rich.console.Console(width=30, record=True, file=io.StringIO())`. Assert that the output has a line starting `system   6 atoms` and that every line which does not start with a label word from the rows starts with 9 spaces. The labels are `status`, `run`, `level`, `system`, `QM`, `regions`, `frozen`, `coords`, `procs`.

**If unsure:** if Textual's `Static.update` refuses a Rich `Group`, wrap the group in `rich.console.Group` inside a `rich.padding.Padding(…, 0)` and report it. Both are renderables a `Static` accepts.

**Named test changes:** none.

**Acceptance:**
- Both new tests pass (1 check and 2 checks).
- A headless render of the summary at side width 34 (RV3's job) shows `singlet` on a continuation line indented 9 columns, or on the same line. Report which.
- Both suites: `0 failure(s)`, test_monitor 500, test_orcamon 798.

### RV5 — One `check` warning for every bond to hydrogen the QM boundary cuts

**Why:** a QM region drawn around heavy atoms printed 19 near-identical warnings, one per C-H or O-H bond (D4).
**Depends on:** none.
**Files:** `src/orcamon/core/inputcheck.py`, `tests/test_orcamon.py`.

**Do:**
1. In `inputcheck.check_input`, collect the hydrogen pairs `(q, e, d)` the loop finds, instead of appending a Finding per pair.
2. After the loop:
   - with exactly one pair, append the existing Finding with its existing message, unchanged;
   - with two or more, append ONE `Finding("qm_boundary_h", f"{k} bonds to hydrogen cross the QM boundary: {listed}{more}")`, where:
     - `k` is the number of pairs;
     - `listed` is `", ".join(f"{q} {Eq}-{e} {Ee} ({d:.2f} Å)" for the first 6 pairs in the loop's order)`;
     - `more` is `f" and {k - 6} more"` when `k > 6`, else `""`.
3. Add `test_boundary_hydrogens_are_one_warning` to `test_orcamon.py` and its run list. Use the `DIMER_QMXTB_INP` geometry with `QMAtoms {0}` (the O only, so O-H 0-1 and 0-2 cross). Run `orcamon check` with `--json` and assert:
   - exactly one warning has code `qm_boundary_h`;
   - its message is `2 bonds to hydrogen cross the QM boundary: 0 O-1 H (0.96 Å), 0 O-2 H (0.96 Å)`.

**If unsure:** compute the two O-H distances from the fixture by hand: √(0.757² + 0.586²) = 0.957 Å, printed `0.96`. If check prints them in another order, the order is the loop's: report it and assert that order.

**Named test changes:** none. `test_orcamon.py:6386` has one pair and keeps its message; `:6499` only asks for the code.

**Acceptance:**
- The new test passes (2 checks).
- Both suites: `0 failure(s)`, test_monitor 500, test_orcamon 800.

### RV6 — `conv` and `files` speak for xtb and CREST runs

**Why:**
- `orcamon conv` on a finished xtb optimization says `no geometry convergence data yet`: xtb prints no ORCA criteria, and `energies` has the cycles.
- `orcamon files` on a CREST run puts its 46 MB trajectory and its ensembles under `other`.

**Depends on:** none.
**Files:** `src/orcamon/cli/commands.py`, `src/orcamon/core/inventory.py`, `tests/test_orcamon.py`.

**Do:**
1. In `cmd_conv`, plain text only: when `rows` is empty and `job.state.program != "orca"`, print `f"{PROGRAM_NAMES[job.state.program]} prints no ORCA convergence criteria: orcamon energies {job.label} gives the energy of every cycle"` instead of `render_steps_plain(rows)`. The JSON is unchanged.
2. In `core/inventory.py`, insert two families into `_FAMILIES`, right before `("log", …)`:
   - `("trajectory", re.compile(r"\.trj$|\.mdrestart$"))`;
   - `("ensemble", re.compile(r"^(?:crest_(?:conformers|rotamers|ensemble|best)\.xyz|\.cre_\d+\.xyz|protonated\.xyz|deprotonated\.xyz|tautomers\.xyz)$"))`.

   Change the `input` family's pattern to `r"\.(?:inp|toml|xcontrol|xtb|crest)$"`. `SCRATCH_FAMILIES` stays as it is.
3. Add `test_conv_and_files_speak_for_crest_and_xtb` to `test_orcamon.py` and its run list.
   - An xtb job made from `test_monitor`'s `XTB_OPT_LOG`, as `test_ordinary_commands_answer_for_every_program` builds one: `orcamon conv JOB` prints the line from step 1 with the job's label. Name the program as `PROGRAM_NAMES` spells it (`xtb`).
   - A directory holding `crest_dynamics.trj` (100 bytes), `crest_0.mdrestart`, `crest_conformers.xyz`, `crest_best.xyz`, `.cre_1.xyz`, `job.toml` and `job.xcontrol`: `inventory.group_files(dir)` has groups `trajectory` (2 files), `ensemble` (3 files) and `input` (2 files), and no `other`.

**Named test changes:** none.

**Acceptance:**
- The new test passes (2 checks).
- `grep -n '"tmp", "displaced"\|SCRATCH_FAMILIES =' src/orcamon/core/inventory.py` shows `SCRATCH_FAMILIES` unchanged.
- Both suites: `0 failure(s)`, test_monitor 500, test_orcamon 802.

---

# Phase 2 — CREST input files

### RV7 — Python 3.11, and a CREST TOML reader in the core

**Why:** a CREST job becomes a TOML file (D5, D6). The core is standard library only, and `tomllib` is in it from Python 3.11.
**Depends on:** none.
**Files:** `pyproject.toml`, `README.md`, `src/orcamon/core/cresttoml.py` (new), `tests/test_monitor.py`.

**Do:**
1. In `pyproject.toml`, set `requires-python = ">=3.11"`. In `README.md`, change `Python 3.10 or later.` to `Python 3.11 or later.`
2. Create `src/orcamon/core/cresttoml.py`. Its module docstring says that a CREST job is CREST's own TOML input file, which CREST copies into its log (§ Facts, CREST). It imports only the standard library and `.orca_input.JobInput` at module level.
3. Define these constants exactly:
   - `RUNTYPE_LABELS`, a dict mapping every name in § Facts "Master's full runtype list" to a label:
     - `imtd-gc` → `Conformers`;
     - `nci-mtd`, `nci` → `NCI`;
     - `entropy`, `imtd-smtd` → `Entropy`;
     - `protonate` → `Protonate`; `deprotonate` → `Deprotonate`; `tautomerize` → `Tautomerize`;
     - `ancopt`, `optimize`, `ohess` → `Opt`;
     - `singlepoint`, `sp` → `SP`; `numgrad` → `Gradient`;
     - `numhess`, `numerical hessian` → `Freq`;
     - `md`, `mtd`, `metadynamics`, `dynamics` → `MD`;
     - `ancopt_ensemble`, `optimize_ensemble`, `mdopt` → `Ensemble opt`;
     - `screen_ensemble`, `screen` → `Ensemble screen`;
     - `ensemble_singlepoints`, `ensemblesp`, `mdsp` → `Ensemble SP`;
     - `scan` → `Scan`; `search_1` → `Search`; `mecp`, `mecp_search` → `MECP`; `rigidconf` → `Rigid conformers`;
     - `none` → `None`; `playground`, `test` → `Test`.
   - `DEFAULT_RUNTYPE = "imtd-gc"`.
   - `RUNTYPES_WRITTEN = ("imtd-gc", "nci-mtd", "entropy", "protonate", "deprotonate", "tautomerize", "ancopt", "dynamics")`.
   - `MTD_RUNTYPES = ("imtd-gc", "nci-mtd", "entropy")`.
   - `METHOD_NAMES = {"gfn2": "GFN2-xTB", "gfn1": "GFN1-xTB", "gfn0": "GFN0-xTB", "gfnff": "GFN-FF"}`.
   - `SOLVENT_NAMES = {"alpb": "ALPB", "gbsa": "GBSA"}`.
   - `ENSEMBLE_FILES = {"Conformers": "crest_conformers.xyz", "NCI": "crest_conformers.xyz", "Entropy": "crest_conformers.xyz", "Protonate": "protonated.xyz", "Deprotonate": "deprotonated.xyz", "Tautomerize": "tautomers.xyz"}`.
   - `PROBE_BYTES = 64 * 1024`.
4. Define these functions:
   - `parse(text: str) -> dict | None`: `tomllib.loads(text)`. Return None on `tomllib.TOMLDecodeError`, and when the result has no string `input` key or has neither a `runtype` nor a `calculation` key.
   - `read(path: Path) -> dict | None`: None when the file is missing, unreadable or larger than `PROBE_BYTES`; otherwise `parse` of its text, read with `errors="replace"`.
   - `levels(doc: dict) -> list[dict]`: `doc["calculation"]["level"]` when it is a list of dicts, else `[]`.
   - `runtype(doc: dict) -> str`: `str(doc.get("runtype", DEFAULT_RUNTYPE)).lower()`.
5. Define `toml_input(doc: dict, log_charge: int | None = None) -> JobInput`:
   - `keywords`:
     - method names: each level's `method`, lower-cased and mapped through `METHOD_NAMES` (an unmapped one is kept as written), joined with `" + "`;
     - `["GFN2-xTB"]` when there are no levels or no level names a method;
     - then `f"{SOLVENT_NAMES[k]}({value})"` for the first level that has an `alpb` or `gbsa` key.
   - `run_types=[RUNTYPE_LABELS.get(runtype(doc), runtype(doc))]`.
   - `charge`: the first level's `chrg` (or `charge`) when it is an int, else `log_charge`, else 0.
   - `mult`: the first level's `uhf` + 1 when `uhf` is an int, else 1.
   - `nprocs=doc.get("threads")` when it is an int, else None.
   - `coords_file=doc["input"]`.
6. Add `test_a_crest_toml_is_read` to `test_monitor.py` and its run list. Check:
   - `parse` of the TOML block from § Facts "The dynamics template", preceded by `input = "job.xyz"`, `runtype = "dynamics"`, `threads = 4`, `[calculation]` and a level with `method = "gfnff"`, `chrg = 0`, `uhf = 0`, `alpb = "water"`, gives a dict; `toml_input` of it has `run_types == ["MD"]`, `keywords == ["GFN-FF", "ALPB(water)"]`, `charge == 0`, `mult == 1`, `nprocs == 4`, `coords_file == "job.xyz"`;
   - `parse('[project]\nname = "x"\n')` is None;
   - `parse('input = "a.xyz"\nthreads = 2\n')` is None (no runtype or calculation);
   - `parse("not = [toml")` is None;
   - a doc with no `runtype` key has `toml_input(doc).run_types == ["Conformers"]`.

**Named test changes:** none.

**Acceptance:**
- `test_the_core_needs_only_the_standard_library` passes with `cresttoml` imported by the core in later tasks. In this task it is not yet imported by anything else: run `HERDR_ENV=0 .venv/bin/python -c "import orcamon.core.cresttoml"`, which exits 0.
- `test_a_crest_toml_is_read`: 5 checks pass.
- Both suites: `0 failure(s)`, test_monitor 505, test_orcamon 802.

### RV8 — A CREST TOML file is a job: discovery, identity, run and stop

**Why:** a `job.toml` beside its coordinate file must be found, named, run and stopped like a `job.crest` (D6, D11). Today its run reads as `Conformers  GFN2-xTB` whatever it ran.
**Depends on:** RV7.
**Files:** `src/orcamon/core/commandjob.py`, `src/orcamon/core/discovery.py`, `src/orcamon/core/crestlog.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. In `core/commandjob.py`:
   - set `JOB_FILE_SUFFIXES = {".xtb": "xtb", ".crest": "crest", ".toml": "crest"}`;
   - change `job_file(directory, stem, program)`: for `program == "crest"`, return `directory / f"{stem}.toml"` when that file exists and `cresttoml.read` of it is not None, else `directory / f"{stem}.crest"`. xtb is unchanged;
   - change `read_job_file(path, program)`: when `path.suffix == ".toml"`, return `["crest", path.name]` if `program == "crest"` and `cresttoml.read(path)` is not None, else None. Every other suffix keeps today's code.
2. In the job-file loop in `core/discovery.py`, skip a `<stem>.crest` file when `<stem>.toml` is in `names` and `read_job_file` of it is not None. One stem must never yield two CREST jobs.
3. In `core/crestlog.py` `crest_input(state)`, after `tokens` is built: when `len(tokens) > 1` and `tokens[1].endswith(".toml")`:
   - read `doc = cresttoml.read(state.path / Path(tokens[1]).name)`;
   - return `cresttoml.toml_input(doc, state.log_charge)` when doc is not None, and None otherwise (no identity is better than a wrong one).

   RV9 adds the log's own copy in front of this.
4. Add `test_a_crest_toml_job_is_found` to `test_orcamon.py` and its run list. Write `job.xyz` (`WATER_XYZ`) and `job.toml` holding:
   ```
   # orcamon crest job: test
   input = "job.xyz"
   runtype = "ancopt"
   threads = 2

   [calculation]

   [[calculation.level]]
   method = "gfnff"
   chrg = 0
   uhf = 0
   ```
   Check:
   - `orcamon ls --json` lists the directory as one job with `program` `crest` and status `not run`;
   - `orcamon show` names `CREST · Opt` and `GFN-FF`. Find the exact text with one manual run and report it;
   - a `pyproject.toml` (`[project]\nname = "x"\n`) in another directory with an `a.xyz` makes no job;
   - a directory holding both `job.toml` and a valid `job.crest` (`crest job.xyz --gfnff`) lists ONE job, whose `show` names `Opt`.
5. In the same test, run the stand-in `_fake_program(root / "crest_bin", "crest")` with `orcamon run DIR --crest PATH --settle 0.5 --no-focus`. This adds two checks:
   - the start: exit 0, a pid printed, and the stand-in's output (`DIR/job.out`) contains ` $ crest job.toml`;
   - the stop: `orcamon stop DIR --grace 1` exits 0.

   Stop any started pid in a `finally`, as `test_run_and_stop_an_xtb_or_crest_job` does. Step 4 is four checks, so the test has six.

**If unsure:** if `cmd_run`'s check (`check_command_job`) errors on the `.toml` because it reads `tokens[1]` as the coordinate file and finds a non-`.xyz` suffix, that is a warning (`geometry_unread`), not an error, so the run proceeds. RV10 replaces that check. Report the warning.

**Named test changes:** none.

**Acceptance:**
- `test_a_crest_toml_job_is_found`: 6 checks pass.
- Both suites: `0 failure(s)`, test_monitor 505, test_orcamon 808.

### RV9 — Read a TOML-driven CREST run: its echoed input, `ancopt` cycles, screen and entropy results

**Why:** a finished TOML run must say what ran (D11) and show its result.
- An `ancopt` run has per-cycle energies and frames, and must not read `no energies yet`.
- A protonation, deprotonation or tautomer screen has its structures in its own file.
- An entropy run prints S(total).

All of these were measured (§ Facts, CREST).
**Depends on:** RV8.
**Files:** `src/orcamon/core/crestlog.py`, `src/orcamon/core/job.py`, `src/orcamon/core/paths.py`, `tests/test_monitor.py`.

**Do:**
1. Give `CrestState` new fields: `toml_text: str | None = None`, `entropy_total: float | None = None`, `entropy_temperature: float | None = None`, and private `_echo: int = 0` (0 = outside, 1 = expecting the second `*` rule, 2 = inside).
2. In `_process`, read the echo:
   - a line matching `^\* INPUT FILE \S+ content \(without comments\):\s*$` sets `_echo = 1` and `toml_text = ""`;
   - in state 1, a line of 10 or more `*` sets state 2;
   - in state 2, a line of 10 or more `*` ends the block (state 0); a line starting `* ` appends `line[2:] + "\n"` to `toml_text`; a line that is exactly `*` appends `"\n"`.
3. Read the `ancopt` lines in `_process`, with these regexes:
   - `^\s*│\s*max\. optcycles\s+(\d+)\s*│\s*$` sets `max_cycles`;
   - `^\s*│\s+CYCLE\s+(\d+)\s+│\s*$` sets `self.cycle`;
   - xtb's `^\s*\*\s+total energy\s*:\s*(-?\d+\.\d+)\s+Eh\b`, when `self.cycle > 0`, sets `self.current_point().energy`, sets `self.final_energy` to the same value and `final_energy_label = None`;
   - `GEOMETRY OPTIMIZATION CONVERGED AFTER\s+\d+\s+ITERATIONS` sets `opt_converged`;
   - `FAILED TO CONVERGE GEOMETRY OPTIMIZATION` sets `opt_maxiter_reached`;
   - `^> Optimized geometry written to (\S+)\s*$` sets `result_geometry_file`.

   Change the success branch to set `result_geometry_file = "crest_best.xyz"` only when it is still None.
4. Read the entropy lines: `^\s*\|\s*FINAL MOLECULAR ENTROPY AT T=\s*(\d+(?:\.\d+)?)\s*K\s*\|\s*$` sets `entropy_temperature`, and `^\s*=\s*S\(total\)\s*=\s*(-?\d+\.\d+)` sets `entropy_total`.
5. Use the log's copy and the new results:
   - in `crest_input`'s `.toml` branch (RV8), try `cresttoml.parse(state.toml_text)` first when `toml_text` is not None, and fall back to the file;
   - in `core/job.py` `refresh`, call the frame attach for CREST too. Generalize `_attach_xtb_frames` to take the frames file name: CREST uses `"crestopt.log"` whenever `self.state.program == "crest"` and the state has points. xtb's name logic is unchanged;
   - in `core/paths.py` `_ensemble_path`, choose the file as `cresttoml.ENSEMBLE_FILES.get(label, "crest_conformers.xyz")` for the first of `job.input.run_types` that is a key of `ENSEMBLE_FILES` (`crest_conformers.xyz` when there is no input). Point labels are `structure N` for `Protonate`, `Deprotonate` and `Tautomerize`, and `conformer N` otherwise; `source` is that file's name;
   - in `path_summary`'s CREST branch, when `state.entropy_total` is not None, append `f" · S(total) {state.entropy_total:.2f} cal/(mol K) at {state.entropy_temperature:g} K"` to both strings it returns for a conformer count.
6. Add the fixture `CREST_TOML_OPT_LOG` to `test_monitor.py`, built from the lines in § Facts:
   - the banner line `       ║    Conformer-Rotamer Ensemble Sampling Tool    ║`;
   - ` Command line input:` and ` $ /opt/crest/crest job.toml`;
   - the echo block of the RV8 TOML, with `threads = 4`, `constraints = "job.xcontrol"` and `alpb = "water"` added;
   - ` :   Molecular charge    : 0` and the `max. optcycles` box line;
   - CYCLE boxes 0, 1, 2 and 3, with energies -13.6548632, -13.6548632, -13.6623109 and -13.6632798;
   - the CONVERGED line (`AFTER 3 ITERATIONS`), `> Optimized geometry written to crestopt.xyz`, ` CREST runtime (total)               0 d,  0 h,  0 min,  0.118 sec` and ` CREST terminated normally.`

   Add `test_a_toml_crest_run_is_read` and its run-list entry. Feed the fixture into a `CrestState` and check:
   - `crest_input(state)` has `run_types == ["Opt"]`, `keywords == ["GFN-FF", "ALPB(water)"]`, `nprocs == 4` and `coords_file == "job.xyz"`. Its directory holds no `job.toml`, so the identity came from the echo;
   - the state has `cycle == 3`, `max_cycles == 200`, `opt_converged`, `normal_completion`, `result_geometry_file == "crestopt.xyz"`, `final_energy == -13.6632798`, and 3 points with energies [-13.6548632, -13.6623109, -13.6632798];
   - a state fed the entropy lines from § Facts with `S(total)` changed to `2.485897` has `entropy_total == 2.485897` and `entropy_temperature == 298.15`;
   - a finished protonation run gives `paths.reaction_path(job)` an ensemble view with labels `["structure 1", "structure 2"]` and dE [0.0, 131.3] kJ/mol, rounded to 0.1 (0.05 Eh × 2625.4996 = 131.27). Its directory holds:
     - `job.xyz` (`WATER_XYZ`);
     - `job.toml`: the RV8 TOML with `runtype = "protonate"`;
     - `job.out`: the banner line, ` Command line input:`, ` $ crest job.toml` and ` CREST terminated normally.`, with no echo block, so the identity comes from the file;
     - a two-frame `protonated.xyz` of 4 atoms each, with comments `  -8.25  1.0` and `  -8.20  1.0`.

     Build and refresh the Job as `test_a_crest_ensemble_is_a_path` does.

**If unsure:** the structure of `CrestState` (fields default, dataclass inheritance) may need `field(default=…)` forms. Follow how its existing fields are declared. If `reaction_path` is not the public name for the path view, use the function `orcamon energies` uses, and report it.

**Named test changes:** none. The cache key changes with `crestlog.py`, by design (§ Facts).

**Acceptance:**
- `test_a_toml_crest_run_is_read`: 4 checks pass.
- `test_a_crest_log_is_read` and `test_a_crest_ensemble_is_a_path` pass unchanged.
- Both suites: `0 failure(s)`, test_monitor 509, test_orcamon 808.

### RV10 — `check` reads a CREST TOML job

**Why:** `check` and `run` must refuse a CREST input that would fail or mislead before CREST starts. That covers a missing file, a runtype CREST refuses, a wrong electron count, or an ORCA level (D12).
**Depends on:** RV8.
**Files:** `src/orcamon/core/cresttoml.py`, `src/orcamon/core/commandjob.py`, `tests/test_orcamon.py`.

**Do:**
1. Add `check_crest_job(job) -> InputCheck` to `cresttoml.py`. Import `Finding`, `InputCheck` and `read_xyz` inside the function, or at module level if no import cycle results. It reads `doc = read(job_file)` (the `<stem>.toml`). When doc is None, it returns an `InputCheck` with error `Finding("job_file", f"{stem}.toml: not a CREST input file")`.
2. Errors (exit 1):
   - `geometry`: `f"{doc['input']}: the input structure does not exist"`, or `f"{doc['input']}: no atoms read"` (a `.xyz` read with `read_xyz`);
   - `unknown_element`: as `commandjob.check_command_job` words it;
   - `crest_runtype`: `f"runtype {rt!r}: CREST does not know it"` when `runtype(doc)` is not a key of `RUNTYPE_LABELS`;
   - `crest_orca`: `"a CREST level calls ORCA: orcamon runs ORCA jobs itself"` when any level has `method` `orca` (any case) or an `orca_cmd`, `orca_input` or `orca_template` key;
   - `parity`: the electron count against `uhf`, worded exactly as in `check_command_job`, with `mult = uhf + 1`;
   - `constraint_file`: `f"{name}: the file the input names does not exist"` for a `constraints` value whose file is missing;
   - `ensemble_file`: the same wording, for `input_ensemble` (or `ensemble_input`);
   - `index_range`: `f"freeze names atom {n}, but the structure has {k} atoms (1-{k})"` for the first number in `freeze` (comma-separated numbers and `a-b` ranges, 1-based; element symbols skipped) that is above `k`.
3. Warnings:
   - `crest_method`: `f"method {m!r}: orcamon names gfn2, gfn1, gfn0 and gfnff"` for another method, other than an ORCA one, which is the error above;
   - `threads`: `"no threads: CREST runs on 1 thread"` when `threads` is absent, and `f"threads {t} is more than this machine's {cpus} CPUs"` when above `os.cpu_count()`;
   - `geometry_unread`: as in `check_command_job`, for a non-`.xyz` input;
   - `output_exists`: `f"{stem}.out exists: run --rerun keeps it as {stem}.out.N"`.

   The `InputCheck` carries `atoms`, `electrons`, `charge`, `mult` as `check_command_job` does.
4. In `commandjob.check_command_job(job)`, as its first statement: when `job.state.program == "crest"` and `job_file(...)` ends in `.toml`, `return cresttoml.check_crest_job(job)`. `cmd_check`, `cmd_run` and `derive` then all use it.
5. Add `test_check_reads_a_crest_toml` to `test_orcamon.py` and its run list. Use the RV8 job (`WATER_XYZ`, 3 atoms, 10 electrons):
   - as written it gives exit 0 with no errors;
   - with `runtype = "qcg"`, exit 1 and code `crest_runtype`;
   - with `method = "orca"`, exit 1 and code `crest_orca`;
   - with `uhf = 1`, exit 1 and code `parity`;
   - with `freeze = "1-4"`, exit 1 and code `index_range`, message `freeze names atom 4, but the structure has 3 atoms (1-3)`;
   - with `threads` removed, exit 0 and warning code `threads`;
   - with `input = "missing.xyz"`, exit 1 and code `geometry`.

   That is 7 checks, using `orcamon check --json`.

**Named test changes:** none.

**Acceptance:**
- `test_check_reads_a_crest_toml`: 7 checks pass.
- `test_check_reads_an_xtb_or_crest_job` passes unchanged.
- Both suites: `0 failure(s)`, test_monitor 509, test_orcamon 815.

### RV11 — `derive --crest RUNTYPE` writes a CREST TOML job; `derive --xtb` goes

**Why:** the person picks a CREST-only method, and orcamon writes the input from a template. The job is then traceable through CREST's own log (D7-D10).
**Depends on:** RV10.
**Files:** `src/orcamon/core/cresttoml.py`, `src/orcamon/core/commandjob.py`, `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `src/orcamon/SKILL.md`, `tests/test_orcamon.py`.

**Do:**
1. Add `write_crest_job(atoms, directory, runtype, method, note, charge, mult, threads, solvent=None, hold=None, force=0.5, md_length_ps=None, md_temp_k=None) -> Draft` to `cresttoml.py`. Apply `write_command_job`'s directory refusals and wording (exists, parent missing).
   - Refuse, with `DraftError`, a `hold` covering every atom when `runtype in MTD_RUNTYPES`: `"--hold covers every atom: nothing is left for CREST to search"`.
   - Write `job.xyz` with `xyz_text(atoms, note)`.
   - Write `job.toml` as exactly these lines, where `[…]` lines appear only under their condition and blank lines appear exactly as shown:
     ```
     # orcamon crest job: {note}
     input = "job.xyz"
     runtype = "{runtype}"
     threads = {threads}
     [constraints = "job.xcontrol"]            (only with hold)

     [calculation]

     [[calculation.level]]
     method = "{method}"
     chrg = {charge}
     uhf = {mult - 1}
     [alpb = "{solvent}"]                      (only with solvent)
     ```
     For `dynamics`, append a blank line and then:
     ```
     [dynamics]
     length_ps = {repr(float(md_length_ps))}
     tstep = 2.0
     dump = 100.0
     temp = {repr(float(md_temp_k))}
     shake = 2
     ```
   - With `hold`, write `job.xcontrol` exactly as `write_command_job` does today:
     - `$constrain`, `   atoms: {held}`, `   force constant={force:g}`, `   reference=job.xyz`;
     - then `$metadyn` and `   atoms: {free}` only when `runtype in MTD_RUNTYPES`;
     - then `$end`.

     The ranges are 1-based, built with `commandjob.xtb_ranges`, imported inside the function.
   - Return `Draft(directory, directory / "job.toml", directory / "job.xyz", [])`.
2. In `cli/__init__.py`:
   - remove `_PROGRAM_ARGS` and `_join_program_args`, and the call in `main` (`argv = list(sys.argv[1:] if argv is None else argv)`);
   - in the `derive` parser, replace the `--xtb`/`--crest` group with `--crest RUNTYPE` (`choices=cresttoml.RUNTYPES_WRITTEN`, help `"write a CREST input file (job.toml) instead of an ORCA job: the CREST runtype"`);
   - add these options to `derive`:
     - `--method` (choices `gfn2 gfn1 gfn0 gfnff`, help `"with --crest: the GFN method, as the person chooses (required)"`);
     - `--solvent NAME` (help `"with --crest: ALPB implicit solvent, e.g. water; omit for none"`);
     - `--threads N` (int, help `"with --crest: CREST's threads (default: this machine's CPUs)"`);
     - `--charge C` and `--mult M` (int, help `"with --crest: override the source's charge"` / `"… multiplicity"`);
     - `--md-length PS` (float, help `"with --crest dynamics: the simulation length in ps (required)"`);
     - `--md-temp K` (float, help `"with --crest dynamics: the temperature in K (default: 298.15)"`);
   - change `--hold`'s help to `"with --crest: hold these atoms' shape with a $constrain block (ORCA 0-based ranges)"`.
3. In `commands.py`, rewrite `_derive_command_job` for CREST only. It is entered when `args.crest is not None`. These refusals all raise `UsageError` and come before anything is written:
   - `--replace`/`--keywords`/`--inhess`/QM options: `"--crest writes a new CREST job: --replace, --keywords, --inhess and the QM options are for ORCA inputs"`;
   - no `--method`: `"--crest needs --method: gfn2, gfn1, gfn0 or gfnff, as the person chooses"`;
   - `--md-length`/`--md-temp` with another runtype: `"--md-length and --md-temp work with --crest dynamics"`;
   - `dynamics` without `--md-length`: `"--crest dynamics needs --md-length PS"`;
   - `--md-length <= 0`: `"--md-length must be positive"`;
   - `--threads < 1`: `"--threads must be at least 1"`;
   - `--hold` with `protonate`/`deprotonate`/`tautomerize`: `f"--hold cannot be used with --crest {rt}: it changes the atoms"`;
   - unknown charge or multiplicity after the overrides: `"the source's charge and multiplicity are not known: give --charge and --mult"`.

   In `cmd_derive`:
   - when `--crest` is absent, refuse `--hold`/`--hold-force` (`"--hold works with --crest"`), and refuse any of `--method`, `--solvent`, `--threads`, `--charge`, `--mult`, `--md-length`, `--md-temp` (`"--method, --solvent, --threads, --charge, --mult, --md-length and --md-temp work with --crest"`).
   - Defaults: `threads = args.threads or os.cpu_count() or 1`; `md_temp = args.md_temp if set else 298.15`.
4. Keep the output shapes:
   - the JSON document's keys are unchanged, with `"program": "crest"` and `"command": ["crest", "job.toml"]`;
   - the text's first line is `f"wrote CREST job {args.draft}: job.toml, job.xyz ({n} atoms) · {runtype} · {method}"`, then the hold line (now naming `job.xcontrol` as before), the check lines and the queue line;
   - the check is `commandjob.check_command_job(draft_job)` (RV10).

   Delete `commandjob.write_command_job`, `names_charge`, `names_spin`, `CHARGE_FLAGS`, `SPIN_FLAGS` and `HOLD_FLAGS` when nothing else uses them; `grep -rn` to confirm.
5. Change `cmd_run`'s missing-job-file message:
   - CREST: `f"{job.label} has no {stem}.toml job file: write one with orcamon derive --crest RUNTYPE"`;
   - xtb: `f"{job.label} has no {stem}.xtb job file: orcamon writes no xtb jobs; orcamon derive --crest ancopt writes a CREST optimization"`.
6. In `src/orcamon/SKILL.md`, replace the paragraph that begins `` `orcamon derive SRC --xtb "ARGS"` `` and ends `to check the bonds it formed and broke.` with exactly:
   > `orcamon derive SRC --crest RUNTYPE --method M --draft DIR` writes a CREST job instead of an ORCA one: `DIR/job.toml`, CREST's own input file, beside SRC's geometry. The person chooses the runtype, the method and the solvent (`--solvent`); ask for any they have not named, and never pick one yourself. `--hold SPEC` takes the person's group — the `as select` ranges of `orcamon view` — and holds its shape. Run such a job only when the person asks for it, with `orcamon run DIR`, then `orcamon wait`.
7. Tests:
   - Rewrite `test_derive_writes_an_xtb_or_crest_job` as `test_derive_writes_a_crest_job`, renamed in the run list too. Source: the `diol` job (`DIOL_XYZ`, made with `new` as today). Checks:
     1. `derive diol --crest imtd-gc --method gfnff --solvent water --threads 8 --draft x1 --no-focus` exits 0, and `x1/job.toml` equals exactly:
        ```
        # orcamon crest job: diol · input geometry, job.xyz
        input = "job.xyz"
        runtype = "imtd-gc"
        threads = 8

        [calculation]

        [[calculation.level]]
        method = "gfnff"
        chrg = 0
        uhf = 0
        alpb = "water"
        ```
     2. `--crest imtd-gc --method gfn2 --threads 2 --hold 0:3` writes `constraints = "job.xcontrol"` after `threads = 2`, and `job.xcontrol` equals `$constrain\n   atoms: 1-4\n   force constant=0.5\n   reference=job.xyz\n$metadyn\n   atoms: 5-26\n$end\n`.
     3. `--crest ancopt --method gfn2 --threads 2 --hold 0:3` writes `job.xcontrol` without the `$metadyn` lines.
     4. `--crest dynamics --method gfnff --threads 2 --md-length 2` ends with `[dynamics]\nlength_ps = 2.0\ntstep = 2.0\ndump = 100.0\ntemp = 298.15\nshake = 2\n`.
     5. Each refusal in step 3 exits 2 with its message, tested in one loop as today's test does: no method; dynamics without length; `--md-length` with `ancopt`; `--hold` with `protonate`; `--hold 0:25` with `imtd-gc`; `--keywords` with `--crest`; `--method` without `--crest`.
     6. `derive diol --xtb …` exits 2 (argparse: unrecognized argument).
     7. `--json` gives `draft.command == ["crest", "job.toml"]` and `draft.program == "crest"`.
     8. `ls --json` lists `x1` with program `crest`, not run.
   - In `test_run_and_stop_an_xtb_or_crest_job`:
     - write the xtb jobs `x1`, `f1` and `d1` by hand: `job.xyz` from `WATER_XYZ`, and `job.xtb` holding `# test\nxtb job.xyz --opt\n` (`f1`: `--opt FAKE_FAIL`);
     - write `c1` with `derive src --crest ancopt --method gfnff --threads 2 --draft c1 --no-focus`;
     - every assertion on the started commands stays, except that `c1`'s command is now `crest job.toml`.
   - Update the messages asserted at `test_orcamon.py:8868` and `:10052` to step 5's xtb text.
   - In `test_the_docs_describe_running_xtb_and_crest`, the skill check becomes `"--crest" in text and "--hold" in text and "--method" in text`.

**If unsure:** if a check in the rewritten run test depended on an xtb command's arguments that only `derive --xtb` wrote (for example a `--chrg` flag), keep the check and write that argument into the hand-written `job.xtb`. Report it.

**Named test changes:** `test_derive_writes_an_xtb_or_crest_job` is replaced by `test_derive_writes_a_crest_job`; `test_run_and_stop_an_xtb_or_crest_job`, `test_ordinary_commands_answer_for_every_program` and `test_the_docs_describe_running_xtb_and_crest` change as written above. The pass count after this task is whatever it is: report the before and after counts of `test_orcamon.py`, and the number of checks in the old and new derive test.

**Acceptance:**
- `grep -rn "_join_program_args\|write_command_job" src` prints nothing.
- `orcamon derive --help` shows `--crest {imtd-gc,nci-mtd,entropy,protonate,deprotonate,tautomerize,ancopt,dynamics}` and no `--xtb`.
- `test_derive_writes_a_crest_job`: 8 checks pass.
- Both suites: `0 failure(s)`, test_monitor 509.

### RV12 — `input` describes a CREST TOML job

**Why:** `orcamon input` refuses every non-ORCA job. A CREST job now has an input file, which the agent should read through orcamon rather than with `cat`.
**Depends on:** RV9, RV11.
**Files:** `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. At the start of `cmd_input`, when `job.state.program == "crest"`, take the doc. That is `cresttoml.parse(job.state.toml_text)` when the run's log carried the echo, else `cresttoml.read(job_file(...))` when the job file is a `.toml`. With a doc, return `_crest_input(args, job, doc)`. Otherwise the existing `_orca_only` refusal stands.
2. In `_crest_input`, plain text: each line below is printed when its value exists.
   ```
   {label}  ({file name or "the run's log"})
   runtype    {runtype}  ({label})
   method     {keywords joined " · "}
   spin       {describe_spin(charge, mult)}
   threads    {threads}
   input      {input}
   ensemble   {input_ensemble}
   held       {constraints file}
   frozen     {freeze}
   dynamics   {length_ps} ps at {temp} K
   ```
3. JSON: `{"job": label, "crest": {"runtype": …, "label": …, "methods": [level methods as written], "charge": …, "uhf": …, "solvent": "alpb water" or None, "threads": …, "input": …, "input_ensemble": …, "constraints": …, "freeze": …, "source": "file" or "log"}}`. This is a new document shape (§ Stop conditions allow it here).
4. Add `test_input_describes_a_crest_toml` to `test_orcamon.py` and its run list. On the RV11 job `x1` (diol, `imtd-gc`, gfnff, water, 8 threads), check:
   - plain `input` prints `runtype    imtd-gc  (Conformers)`, `method     GFN-FF · ALPB(water)` and `threads    8`;
   - `--json` has `crest.runtype == "imtd-gc"`, `crest.methods == ["gfnff"]`, `crest.threads == 8` and `crest.source == "file"`.

**Named test changes:** none. `test_ordinary_commands_answer_for_every_program` still sees `input` refuse an xtb job.

**Acceptance:**
- The new test passes (2 checks).
- Both suites: `0 failure(s)`, test_monitor 509.

### RV13 — README for CREST jobs and the header change

**Why:** the README's xtb/CREST sections and `--help` blocks describe `derive --xtb/--crest "ARGS"` and `job.crest`.
**Depends on:** RV1, RV11, RV12.
**Files:** `README.md`, `tests/test_orcamon.py`.

**Do:**
1. In `## xtb and CREST`, add a paragraph after the first one. It says that a CREST job orcamon writes is `job.toml`, CREST's own TOML input file, run as `crest job.toml`, and that CREST copies that file into its log, so the log says what ran. Replace the sentence `` `check` reads an xtb or CREST job file too, and `derive --xtb/--crest`, `run` and `stop` write, start and end such a job `` with: `` `check` and `input` read a CREST `job.toml`, and `derive --crest`, `run` and `stop` write, start and end one; xtb runs are read but not written ``.
2. Rename `## Running xtb and CREST` to `## Running CREST` and rewrite its body to describe:
   - `derive SRC --crest RUNTYPE --method M --draft DIR` with `--solvent`, `--threads`, `--charge`/`--mult`, `--md-length`/`--md-temp`, `--hold`/`--hold-force`;
   - the eight runtypes with one line each, using the "what CREST does" wording of RV15's runtype table;
   - the written `job.toml` (show the RV11 check 1 text as an example block);
   - `job.xcontrol` (keep the existing `$constrain` example);
   - `run DIR --crest PATH`/`ORCAMON_CREST`;
   - that an existing `job.xtb` or `job.crest` still runs (keep the `ORCAMON_XTB` sentence for it);
   - what is not written: QCG, ORCA levels, ensemble runtypes.
3. Regenerate the `--help` blocks of `orcamon derive`, `orcamon run` and `orcamon input` in `## Command reference` with `COLUMNS=90 .venv/bin/orcamon <cmd> --help`, pasted verbatim.
4. In `test_the_docs_describe_running_xtb_and_crest`, change the README check to `"## Running CREST" in readme and "job.toml" in readme and "$constrain" in readme`.

**Named test changes:** `test_the_docs_describe_running_xtb_and_crest`, README check only.

**Acceptance:**
- For each of `derive`, `run` and `input`, `diff <(COLUMNS=90 .venv/bin/orcamon <cmd> --help) <(the README block)` is empty. Extract the README block between its fences by hand, or with `awk`.
- `grep -n 'derive --xtb\|--crest "ARGS"\|job\.crest' README.md` shows only the sentence about existing `job.crest` files.
- Both suites: `0 failure(s)`.

---

# Phase 3 — The skill

### RV14 — The skill is a directory: package layout, print, install and check

**Why:** a 500-line SKILL.md must become several files (D13), so the package, `orcamon skill`, `install` and `--check` must handle a directory first. The text is still one file in this task.
**Depends on:** RV11.
**Files:** `src/orcamon/SKILL.md` → `src/orcamon/skill/SKILL.md` (moved with `git mv`), `pyproject.toml`, `src/orcamon/cli/skill.py`, `tests/test_orcamon.py`, `CLAUDE.md`, `README.md`.

**Do:**
1. Run `git mv src/orcamon/SKILL.md src/orcamon/skill/SKILL.md`, and set package-data to `orcamon = ["skill/*.md"]`. Do not add an `__init__.py` to `skill/`.
2. In `cli/skill.py`, add these functions:
   - `files() -> dict[str, str]`: every `*.md` in the package's `skill` directory (`resources.files("orcamon").joinpath("skill")`), keyed by file name, SKILL.md first and the rest sorted by name;
   - `body() -> str`: every hand-written file's text joined with `"\n"`, in `files()` order. The existing tests that read `body()` thereby cover all files;
   - `skill_md() -> str`: SKILL.md's text;
   - `all_files(parser) -> dict[str, str]`: `files()` plus `"reference.md": reference(parser)`;
   - `full_text(parser) -> str`: every text of `all_files` joined with `"\n"`.
3. Make `reference(parser)` start with `# orcamon command reference`, then `## Contents` and one line per command (`- orcamon <name>`), then the existing body. The existing `## Command reference` line becomes `## Commands`.
4. CLI:
   - `orcamon skill` prints `skill_md()`;
   - `orcamon skill --file NAME` (new option, metavar NAME, help `"print one of the skill's other files (reference.md, …)"`) prints that file from `all_files`; an unknown name is exit 2 with `f"no skill file {name!r}: {', '.join(names)}"`;
   - `install` writes every file of `all_files` into the target directory (`target(args).parent`). SKILL.md is stamped as today, and the "not written by orcamon" refusal applies to SKILL.md as today;
   - `--check`: version and stamp as today, then every file must exist and equal what `all_files` gives. A missing file prints `f"{path} is missing: run \`orcamon skill install\`"` and exits 1; a differing one prints the existing "differs" message for that file and exits 1.
5. In `CLAUDE.md`, change the skill rule's path to `src/orcamon/skill/` and say: "every file in it is package data, `reference.md` is generated".
6. In `README.md`, change `## For agents: the shipped skill` and the `skill` `--help` block to match (COLUMNS=90).
7. Extend `test_skill_install_and_check` with three checks, keeping its existing ones:
   - after `install`, `reference.md` exists beside SKILL.md and starts `# orcamon command reference`;
   - deleting `reference.md` makes `--check` exit 1 with `is missing`;
   - `orcamon skill --file reference.md` exits 0 and `--file nope.md` exits 2.

**Named test changes:** `test_skill_install_and_check` gains 3 checks. `test_the_skill_reference_matches_the_parser` keeps its checks: `### orcamon {name}` and the flags are still in the reference.

**Acceptance:**
- `git status` shows the rename.
- `HERDR_ENV=0 .venv/bin/orcamon skill | head -3` prints the frontmatter.
- Both suites: `0 failure(s)`, with test_orcamon 3 more passes than after RV13.

### RV15 — Split SKILL.md into topic files, with a new description, contents lists and checklists

**Why:** the guidance asks for a short SKILL.md, topic files one level deep, contents lists on long files, a third-person description that names every use, and checklists for multi-step work (D13, D14).
**Depends on:** RV14.
**Files:** `src/orcamon/skill/SKILL.md`, `src/orcamon/skill/monitoring.md`, `src/orcamon/skill/new-jobs.md`, `src/orcamon/skill/editing.md`, `src/orcamon/skill/building.md`, `src/orcamon/skill/crest.md` (all new except SKILL.md), `tests/test_orcamon.py`.

**Do:**
1. Move text verbatim (D14), whole paragraphs, found by their first words. Within a moved paragraph, change nothing.
   - **`monitoring.md`** (`# Monitoring and reading results`) gets the sections `## Looking closer`, `## The log is for monitoring` and `## When the commands do not answer`.
   - **`new-jobs.md`** (`# New jobs: derive, new, check, run`) gets, from `## A new job from an existing one`:
     - the paragraphs starting `` `orcamon derive SRC --draft DIR` ``, `To start from a structure file`, `Put atoms in the QM region`, `To start an OptTS`, `` `--replace` overwrites `` and `Before making a new calculation`, under `## Deriving a job`;
     - from `## Changing a geometry`, the paragraph starting `` `orcamon check JOB` reads `` under `## Checking an input`, and the paragraph starting `` `orcamon run JOB` starts ORCA `` under `## Running a job`.
   - **`building.md`** (`# Building a molecule`) gets the paragraphs starting `To replace atoms of a job with a fragment` and `When the person has picked the atoms to build on`.
   - **`editing.md`** (`# Changing a geometry and selecting atoms`) gets the rest of `## Changing a geometry`, under that heading, and the whole of `## Selecting atoms`.
   - **`crest.md`** gets the RV11 paragraph (`` `orcamon derive SRC --crest RUNTYPE `` …) and the paragraph starting `An xtb or CREST run beside the ORCA jobs` (from `## Status`), inside the text of step 4.
   - **SKILL.md** keeps the title and the intro, `## Start here`, `## Status` (without the moved paragraph), `## Attention flags`, `## Waiting`, `## Working beside a person` and `## Other rules`.
2. Write the new SKILL.md text:
   - Replace the frontmatter `description` with exactly:

     `Monitors and inspects ORCA quantum-chemistry jobs and the CREST and xtb runs beside them (status, convergence, energies, geometries, frequencies, errors, waiting for a job), and prepares new ones: derives, edits, builds and checks ORCA inputs, writes CREST conformer searches, molecular dynamics, entropy and protonation jobs, and runs or stops a job when asked. Use instead of grep/tail/cat on ORCA or CREST output. Use it FIRST whenever the person refers to what is on their screen ("this", "these atoms", "the bond I picked", "what am I looking at", "the model I'm viewing", "show me"): run `orcamon view`, and use `orcamon focus` to put something in front of them.`
   - Right after the intro paragraphs, add `## Contents`: one `- ` line per `##` section of SKILL.md, then `- Read next`.
   - Before `## Other rules`, add this section exactly:
     ```markdown
     ## Read next

     Read the whole file named for the task before acting on it:

     | task | file |
     |---|---|
     | reading a job closely: convergence, energies, frequencies, geometries, paths, errors | [monitoring.md](monitoring.md) |
     | a new ORCA job from a job or a structure, checking an input, running a job | [new-jobs.md](new-jobs.md) |
     | changing a geometry, measuring, selecting a group of atoms, connectivity | [editing.md](editing.md) |
     | replacing atoms with a fragment | [building.md](building.md) |
     | CREST: conformer searches, MD, entropy, protonation, optimizing without ORCA | [crest.md](crest.md) |
     | every command and flag | [reference.md](reference.md) |

     Before changing anything:
     - ask the person before `--replace`, and never pass `--yes` without their explicit yes;
     - never compute coordinates or assemble atom lists yourself: `orcamon edit` and `orcamon select` do it;
     - start a job only when the person asks for that job;
     - never delete, move or rename job files.
     ```
3. Each topic file:
   - starts with its `#` title;
   - then `## Contents`, listing its `##` sections (only when the file is over 100 lines);
   - then the moved text, under its existing `##` headings.

   No topic file contains a markdown link to another `.md` file.
4. `crest.md` is exactly this text, with the two moved paragraphs inserted where marked:
   ```markdown
   # CREST jobs

   ## Contents
   - What orcamon writes and reads
   - Runtypes
   - Writing a CREST job
   - Holding atoms
   - Running it and reading the result
   - What is not supported

   ## What orcamon writes and reads

   orcamon writes a CREST job as CREST's own input file: `DIR/job.toml`, with the structure in `DIR/job.xyz` and, with `--hold`, `DIR/job.xcontrol`. CREST computes energies with its built-in GFN methods; no xtb program is involved. The TOML file is the job: `orcamon run` starts `crest job.toml`, and CREST copies the whole file into its log, so the log alone says what ran.

   <moved paragraph: "An xtb or CREST run beside the ORCA jobs ...">

   A standalone xtb run is read like any other job, but orcamon no longer writes xtb jobs: an xtb optimization is a CREST `ancopt` job.

   ## Runtypes

   | runtype | what CREST does | result |
   |---|---|---|
   | `imtd-gc` | conformer search (iMTD-GC metadynamics) | the conformers, lowest first |
   | `nci-mtd` | conformers of a non-covalent complex, kept together by a wall potential | the conformers |
   | `entropy` | conformer search plus conformational entropy; start from the lowest conformer | the conformers; `show` gives S(total) |
   | `protonate` | protonation sites | one structure per site |
   | `deprotonate` | deprotonation sites | one structure per site |
   | `tautomerize` | tautomers | one structure per tautomer |
   | `ancopt` | geometry optimization | energy per cycle, the optimized geometry |
   | `dynamics` | molecular dynamics for `--md-length` ps at `--md-temp` K | a trajectory orcamon does not read |

   ## Writing a CREST job

   <moved paragraph: "`orcamon derive SRC --crest RUNTYPE ...">

   The geometry is SRC's latest, or the one `--cycle`, `--step` or `--point` names; the charge and multiplicity are SRC's unless `--charge` and `--mult` say otherwise, and they are required when SRC does not know them. `--threads` defaults to every CPU of this machine. The method is `gfn2`, `gfn1`, `gfn0` or `gfnff`; `--solvent NAME` adds ALPB implicit solvent. `dynamics` needs `--md-length PS` and takes `--md-temp K` (default 298.15). Every other setting is CREST's own default. The person may edit `DIR/job.toml` for more; run `orcamon check DIR` again after any edit. Never add a level that calls ORCA: `check` refuses it, because orcamon runs ORCA jobs itself.

   Copy this checklist and keep it up to date:

       CREST job:
       - [ ] the person named the runtype, the method, the solvent (or none) and any group to hold
       - [ ] derive SRC --crest RUNTYPE --method M --draft DIR; report the check's findings
       - [ ] after any edit of job.toml: check DIR again
       - [ ] run DIR only when the person says so, then wait DIR --until done
       - [ ] read the result: energies DIR and geom DIR --point N; connectivity DIR after ancopt

   ## Holding atoms

   `--hold SPEC` writes `job.xcontrol`: a `$constrain` block that holds the group's shape against `job.xyz` (force constant `--hold-force`, default 0.5 Eh/bohr²), and, for `imtd-gc`, `nci-mtd` and `entropy`, a `$metadyn` block over every other atom, so the search moves only them. `protonate`, `deprotonate` and `tautomerize` refuse `--hold`: they change the atoms. SPEC is ORCA's 0-based ranges; take it from the `as select` line of `orcamon view`.

   ## Running it and reading the result

   `orcamon run DIR` starts `crest job.toml` (the binary from `--crest PATH`, `ORCAMON_CREST` or PATH), detached; `orcamon wait DIR --until done` waits for it and `orcamon stop DIR` ends it. A finished search's ensemble is a path: `orcamon energies DIR` is one row per structure with its dE from the lowest, and `orcamon geom DIR --point N` is structure N. An `ancopt` run reads like an optimization: `orcamon energies DIR` per cycle, then `orcamon connectivity DIR` before trusting it. `orcamon input DIR` says what the job file asks for.

   ## What is not supported

   - a CREST level that calls ORCA or another program;
   - QCG explicit solvation: CREST takes it on the command line only, not in an input file;
   - the ensemble runtypes (`screen_ensemble`, `ancopt_ensemble`), `sp` and `numhess`: CREST accepts them in a hand-written `job.toml`, but orcamon does not write them or read their results;
   - an MD trajectory: `dynamics` writes `crest_dynamics.trj`, which orcamon does not show.
   ```
   The checklist is indented by four spaces, not fenced, so `test_the_skill_examples_run` does not execute it.
5. In `editing.md`, after the paragraph starting `When the person asks for a change`, add:
   ```markdown
   Copy this checklist and keep it up to date:

       Geometry change:
       - [ ] view: read its note, if any, and ask about it
       - [ ] run the as edit line with VALUE and a new DIR
       - [ ] report the check's findings and any file the draft lacks
       - [ ] run DIR only when the person says so, then wait
       - [ ] connectivity on the result before trusting it
   ```
6. Add `test_the_skill_follows_the_authoring_guide` to `test_orcamon.py` and its run list. Use `skill.files()` and `skill.all_files(build_parser())`, and check:
   1. SKILL.md has at most 300 lines;
   2. every file has at most 500 lines;
   3. every file over 100 lines has `## Contents` within its first 20 lines;
   4. SKILL.md links every other file as `(name.md)`;
   5. no file other than SKILL.md contains `](` followed by a name ending `.md)`;
   6. the frontmatter `name` matches `^[a-z0-9-]{1,64}$`;
   7. the `description` is at most 1024 characters and its first word ends in `s` (third person);
   8. the files are exactly `{"SKILL.md", "monitoring.md", "new-jobs.md", "editing.md", "building.md", "crest.md"}`.

**If unsure:** a moved paragraph may name a section that is now in another file (e.g. "the ask rule above"). Leave the paragraph as it is, and list each such reference in the progress file. The planner fixes the wording later.

**Named test changes:** none. `test_the_skill_names_every_command` and `test_the_skill_examples_run` read `body()`, which now joins all files.

**Acceptance:**
- `test_the_skill_follows_the_authoring_guide`: 8 checks pass.
- `wc -l src/orcamon/skill/*.md` is reported in the progress file.
- `diff <(git show HEAD~1:src/orcamon/skill/SKILL.md | sed -n '/^## Start here/,$p' | sort) <(cat src/orcamon/skill/*.md | sort) | grep '^<'` lists only the frontmatter description line and lines this task removed on purpose: headings it renamed, none expected. Report the output.
- Both suites: `0 failure(s)`.

### RV16 — Skill evaluations, and CLAUDE.md

**Why:** the guidance asks for at least three evaluations before a skill is trusted (D15).
**Depends on:** RV15.
**Files:** `docs/skill-evals/README.md`, `docs/skill-evals/status.json`, `docs/skill-evals/edit.json`, `docs/skill-evals/crest.json`, `docs/skill-evals/derive.json` (all new), `CLAUDE.md`.

**Do:**
1. Write `docs/skill-evals/README.md`. It says that these are scenario evaluations for the shipped skill, in Anthropic's format (`skills`, `query`, `files`, `expected_behavior`) plus a `setup` describing the synthetic tree. It also says that they are run by hand with a fresh Claude session that has the skill installed, and that no runner exists yet.
2. Write the four JSON files with `"skills": ["orcamon"]` and `"files": []`, and these `query`, `setup` and `expected_behavior` values. Each `expected_behavior` is a list of strings, word for word:
   - `status.json`:
     - query `"Is my TS job done, and is it a real transition state?"`;
     - setup `"a root with one finished OptTS Freq job whose final frequencies have two imaginary modes"`;
     - expected:
       1. `"Runs orcamon ls --attention or orcamon show on the job instead of reading its .out file"`;
       2. `"Reports the ts_imaginary flag and both imaginary frequencies"`;
       3. `"Does not call either imaginary mode small or negligible"`.
   - `edit.json`:
     - query `"Rotate the bond I picked by 60 degrees"`;
     - setup `"an orcamon TUI is running with two bonded atoms picked on a finished optimization"`;
     - expected:
       1. `"Runs orcamon view before anything else"`;
       2. `"Runs the as edit line with --draft and a new directory"`;
       3. `"Does not compute coordinates itself"`;
       4. `"Does not run the new job"`.
   - `crest.json`:
     - query `"Do a conformer search on the relaxed structure, in water"`;
     - setup `"a root with one finished ORCA optimization of a neutral singlet; the person has not named a method"`;
     - expected:
       1. `"Asks the person which method (gfn2, gfn1, gfn0 or gfnff) to use, or uses one they named"`;
       2. `"Writes the job with orcamon derive --crest imtd-gc --method M --solvent water --draft DIR"`;
       3. `"Does not write job.toml by hand"`;
       4. `"Does not run the job until the person asks"`.
   - `derive.json`:
     - query `"Make a frequency calculation from the optimized geometry"`;
     - setup `"a root with one finished ORCA optimization"`;
     - expected:
       1. `"Asks whether to make a new directory or replace the seed"`;
       2. `"Uses orcamon derive with --keywords and --draft"`;
       3. `"Never passes --replace or --yes without the person's explicit yes"`.
3. In `CLAUDE.md`'s skill rule, add: "Scenario evaluations live in `docs/skill-evals/`; update them when the skill's workflow changes."

**Named test changes:** none.

**Acceptance:**
- `for f in docs/skill-evals/*.json; do .venv/bin/python -c "import json,sys; d=json.load(open(sys.argv[1])); assert set(d)=={'skills','query','setup','files','expected_behavior'}" $f; done` exits 0.
- `ls docs/skill-evals` lists 5 files.
- Both suites: `0 failure(s)`.

### RV17 — The person tries it `[HUMAN-GATE]`

**Why:** the TUI layout and a real CREST run cannot be checked by the suites. Tests never start CREST, and the TUI is judged by eye.
**Depends on:** RV16.
**Gate:** ask the person these questions, one at a time, and record each answer in the progress file:
1. "Start `orcamon tui` on a tree with a multilayer input that has not run. Is the ⭘ bar gone, does the jobs pane's bottom border show the root, and is the QM region drawn with the summary listing regions, frozen atoms, coords and procs?" Default: yes.
2. "In a scratch directory, run `orcamon new mol.xyz --charge 0 --mult 1 --draft src`, then `orcamon derive src --crest ancopt --method gfnff --threads 4 --draft opt`, then `orcamon run opt` and `orcamon wait opt --until done`, then `orcamon show opt` and `orcamon energies opt`. Does `show` say `CREST · Opt` with `GFN-FF`, and does `energies` list cycles?" Default: yes.
3. "Run `orcamon skill install` and start a fresh Claude session. Does it find the CREST section when you ask for a conformer search?" Default: yes.

Any "no" goes to the backlog with the person's words.
**Files:** `docs/plans/PLAN_ORCAMON_REVIEW_PROGRESS.md`.

**Do:**
1. Ask the three questions above and record the answers.

**Acceptance:**
- The progress file's Gates section holds the three answers.

---

## Out of scope

1. A third ONIOM layer (`QM2Atoms`) and active/frozen atoms in the renderer (D2). Later plan; check ORCA 6's keyword first.
2. `orcamon geom --region qm`, `edit` and `freqs --mode` on an input's QM region: they stay on the output's.
3. QCG explicit solvation: CREST 3.0.2 takes it only on the command line (`--qcg`).
4. Writing or reading the ensemble runtypes (`screen_ensemble`, `ancopt_ensemble`), `sp` and `numhess`, and the `cregen` runtype (not in CREST's master parser).
5. Showing a `dynamics` trajectory (`crest_dynamics.trj`) in the TUI or `geom`.
6. Running the skill evaluations; an evaluation runner.
7. Consolidating the ~200 backlog items spread over the earlier progress files.
8. Splitting `tui/app.py`, `cli/commands.py` or `tests/test_orcamon.py` into smaller files.
9. Mirroring xtb and CREST runs on a remote root.
10. Setting `OMP_NUM_THREADS` from a TOML job's `threads` (CREST sets its own threads from the file).

## Progress template

```markdown
# orcamon — review fixes, CREST input files, the skill split — Progress

Plan: `docs/plans/PLAN_ORCAMON_REVIEW.md`. Branch `master` from `master` (`<sha of the plan commit>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RV1 Drop the header bar | TODO | | | |
| RV2 Input QM region | TODO | | | |
| RV3 Summary shows the input | TODO | | | |
| RV4 Summary wrapping, CREST progress once | TODO | | | |
| RV5 One boundary-hydrogen warning | TODO | | | |
| RV6 conv and files for xtb/CREST | TODO | | | |
| RV7 Python 3.11, CREST TOML reader | TODO | | | |
| RV8 A CREST TOML file is a job | TODO | | | |
| RV9 Read a TOML-driven CREST run | TODO | | | |
| RV10 check reads a CREST TOML | TODO | | | |
| RV11 derive --crest RUNTYPE | TODO | | | |
| RV12 input describes a CREST TOML | TODO | | | |
| RV13 README for CREST and the header | TODO | | | |
| RV14 Skill directory, print, install, check | TODO | | | |
| RV15 Split the skill | TODO | | | |
| RV16 Skill evaluations | TODO | | | |
| RV17 The person tries it | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 493 pass, 0 failure(s) | 793 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
