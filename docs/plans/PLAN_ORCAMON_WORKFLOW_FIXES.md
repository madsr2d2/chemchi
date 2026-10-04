# orcamon — fixes from the agent-workflow run review (FX1–FX3)

**Written:** 2026-10-04. **Verified against:** `master` at `53d6a0c` (the end of the WF1–WF12 run; every file, line and signature below was read there; suite counts 427/578 were measured there).
**Branch:** `master` (the agents commit straight to `master`, per `CLAUDE.md`).
**Progress file:** `docs/plans/PLAN_ORCAMON_WORKFLOW_FIXES_PROGRESS.md` (template at the end).

The review of the WF1–WF12 run (`docs/plans/PLAN_ORCAMON_AGENT_WORKFLOW.md`) found three defects that the plan itself caused. `orcamon clean` deletes files of a SIBLING job whose stem starts with `<stem>_` (reproduced: `clean opt` lists `opt_ts.gbw`, `opt_ts.tmp` and `opt_ts_D00001.gbw`), even while that sibling runs. `derive`, `clean` and `files` act on a remote root's local mirror, which holds only `.inp`, `.out` and `.xyz` files. And `derive --replace` / `edit --replace` can overwrite the seed with a partial-system geometry. **The goal a deviation must still meet:** `clean` never touches another job's files, the three commands refuse a remote root the way `edit` already does, and a replace refuses a geometry smaller than the system before any file is written — with every existing test passing unchanged.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer and report tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` | 427 `pass` lines, last line `0 failure(s)` | ~1 s |
| CLI, TUI and skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_fx/xdg XDG_STATE_HOME=/tmp/orcamon_fx/state .venv/bin/python tests/test_orcamon.py` | 578 `pass` lines, last line `0 failure(s)` | ~90 s; give the bash call a timeout of at least 300000 ms |

Count `pass` lines with `<command> | grep -c '^  pass'`. Each task states the count it must end at.

Every task runs both commands, with the stated environment variables. `tests/test_monitor.py` and `tests/test_orcamon.py` are the whole suite.

A new test is invisible until its name is added to the explicit list in `if __name__ == "__main__":` at the bottom of the file it lives in. Every task that adds a test must add its call to that list.

The two files never define the same top-level name; a fixture both need lives in `tests/test_monitor.py` and `tests/test_orcamon.py` imports it.

Two tests are known to be flaky under CPU load (the WF run saw each fail once and pass on rerun): the `test_monitor.py` render-time check "140 atoms at 940x900 in under 250 ms" and `test_w_asks_for_the_keywords` (`NoMatches: No nodes match '#geometry'`). If one of them, and only one of them, fails, rerun the suite once on its own before treating it as a failure; report the rerun in the progress note.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- the measured baseline differs from `427`/`578` (`test_monitor`/`test_orcamon`) for a reason other than this plan's own earlier tasks (report the measured counts);
- a hand-derived expected value in this plan does not hold after the change is implemented as written (report the measured value; do not change the expected value or the design to make it pass);
- an existing test fails and the fix would mean changing that test's assertion, expected value or tolerance (this plan allows NO existing-test edits);
- the working tree has changes not made by this plan's tasks.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never edit `CLAUDE.md`, the root `README.md` or a progress file of another plan; they are the user's. (`src/orcamon/SKILL.md` is orcamon's and FX2 must edit it.)
- Never `git add -A`, `git add .` or `git commit -a`; stage the files the task lists, by path.
- Never push.
- Never add a new root `test_*.py` file; new tests go in `tests/test_monitor.py` or `tests/test_orcamon.py`.
- Never change an existing test's assertion, expected value or tolerance.
- Never add a dependency. `core` and `cli` import only the standard library at module level (`test_the_core_needs_only_the_standard_library`).
- Never put thesis paths, job names or chemistry names into orcamon's package code or its shipped skill (`test_the_skill_is_general`).
- Never change a JSON document's key set; none of these tasks needs to.
- Never touch a real job: every test builds a synthetic tree under `tempfile.TemporaryDirectory()` (or `_Tree()` / `_Remote()`), and no task starts ORCA. Anything that would start the TUI sets `HERDR_ENV=0`.
- Never run `orcamon` against the user's cache or state: every manual command sets `XDG_CACHE_HOME` and `XDG_STATE_HOME` to `/tmp/orcamon_fx/`.

## Scope

**In scope:** `inventory.scratch_files` skipping a sibling job's files (FX1); `derive`, `clean` and `files` refused on a remote root (FX2); `draft.write_replace` refusing a partial geometry (FX3); the tests for each; the one `src/orcamon/SKILL.md` sentence FX2 names.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | One small plan fixes the three defects the WF1–WF12 run review ranked "fix now"; the rest of that run's backlog waits for a later plan. | user, 2026-10-04 |
| D2 | `scratch_files(directory, stem)` keeps its current rule (names starting `<stem>.` or `<stem>_` in a scratch family, never `<stem>.gbw`) and additionally SKIPS every name that belongs to another job in the same directory. A name's OWNER is the LONGEST stem `s` among `discovery.stems_in(directory)` plus `stem` itself for which the name starts with `s + "."` or `s + "_"`; a name is selected only when its owner is `stem`. So cleaning `opt` skips `opt_ts.tmp` (owner `opt_ts`), and cleaning `opt_ts` still selects `opt_ts.tmp` even though it also starts with `opt_` (the longer stem wins). No running check of the sibling is needed, because its files are never selected. | planner, review 2026-10-04 (accepted by user) |
| D3 | `derive`, `clean` and `files` join `REMOTE_REFUSED`. A remote mirror keeps only each stem's `.inp`, `.out` and the `.xyz` files (`remote_helper.listing`), so `files` and `clean` would describe a mirror with no scratch in it, and `derive` would write a job into the mirror that never reaches the remote machine. The refusal is the existing one (`orcamon <command> works only on a local root for now: …`, exit 2). | planner, review 2026-10-04 (accepted by user) |
| D4 | `write_replace` refuses a geometry with fewer atoms than `job.system_atoms()`, with the message `the geometry has {len(atoms)} atoms but the system has {n}: a replace needs the whole system's geometry`, BEFORE any backup or write — the same check `write_draft` makes (`draft.py:226-229`), worded for a replace. Both `derive --replace` and `edit --replace` reach it through `write_replace`, and the CLI already turns a `DraftError` into exit 2. | planner, review 2026-10-04 (accepted by user) |

## Facts (verified 2026-10-04)

**Environment.** `/home/madsr2d2/dev/orcamon/.venv/bin/python` is Python 3.12.3; orcamon is installed editable in that venv. The package is `src/orcamon/`. No ORCA job is running. No network is needed or allowed.

**Suite baseline.** `tests/test_monitor.py`: 427 `pass`, `0 failure(s)`, ~1 s. `tests/test_orcamon.py`: 578 `pass`, `0 failure(s)`, ~90 s (measured at `53d6a0c`).

**Test harness.**
- `tests/test_orcamon.py`: `check(label, ok, detail="")` (line 36) prints `  pass`/`  FAIL`; `_orcamon(argv) -> (code, stdout, stderr)` (line 323) runs the CLI in-process; `_json(argv) -> (code, doc|None, err)` (line 334) appends `--json` itself. `_Tree` (line 343) builds the synthetic tree under a temp dir; `_Remote` (line 5801) is the same tree behind a stand-in ssh: `t.root` is the "remote" tree, `t.spec` is `f"fakehost:{t.root}"`, and `t.root.parent` is a scratch directory outside the tree. `_DONE` (line 119) is ORCA's `****ORCA TERMINATED NORMALLY****` line.
- `tests/test_orcamon.py::test_commands_answer_on_a_remote_root` (line 6173) already asserts that `edit`, `check`, `run` and `stop` exit 2 with `works only on a local root` in stderr on `R = ["--root", t.spec, "--liveness", "mtime"]` (lines 6250–6262). `test_clean_removes_only_scratch` is at line 5519; its call is in `__main__` at line 7150.
- `tests/test_monitor.py`: imports `Job` (line 37) and `Liveness` (line 38) at module level. `test_a_draft_is_a_new_job_beside_the_old` (line 3450) is the pattern for calling the draft functions directly: `job = Job(dir, "job", root)`, `job.refresh(Liveness(None, "mtime"))`, and a local `message(call)` helper that returns `str(DraftError)`. Its 5-atom geometry `F` is `[("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0), ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]`; `xyz_text(atoms, comment)` (from `orcamon.core.draft`) writes an XYZ file's text. `test_a_draft_takes_new_keywords()` is called at line 4148 in `__main__`.

**Clean** (`src/orcamon/core/inventory.py`): `scratch_files(directory, stem) -> list[Path]` (line 80) scans `os.scandir(directory)`, skips non-files and `f"{stem}.gbw"`, keeps names starting `f"{stem}."` or `f"{stem}_"` whose `family(name)` is in `SCRATCH_FAMILIES = ("displaced", "cosmo", "gbw", "tmp")`, and returns them sorted by name. `inventory.py` imports only `os`, `re`, `dataclasses`, `pathlib`. `cmd_clean` (`src/orcamon/cli/commands.py:1564`) calls it after `_refuse_if_running(job, ...)`, which checks only THIS job's status and driver pids.

**Discovery** (`src/orcamon/core/discovery.py`): `stems_in(job_dir: Path) -> list[str]` (line 94) returns every job stem in one directory, sorted: names ending `.inp` that are not ORCA's generated `(_D\d+)?.scfgrad.inp` inputs and that `looks_like_orca_input`. It is standard-library only and does not import `inventory`.

**Remote refusal** (`src/orcamon/cli/commands.py`): `REMOTE_REFUSED = frozenset({"edit", "check", "run", "stop"})` (line 50). The remote hook (lines ~140–160) runs BEFORE the command, and for a command in the set returns `_error(f"`orcamon {command}` works only on a local root for now: {mirror.spec} is a mirror of another machine")` (exit 2) without syncing or resolving any job. `src/orcamon/SKILL.md` line 341–342 says: "`orcamon edit`, `orcamon check`, `orcamon run` and `orcamon stop` refuse on a remote root for now." The mirror keeps only each stem's `.inp`, its `.out`, and `.xyz` files up to 64 MB (`src/orcamon/core/remote_helper.py::listing`, line 45).

**Replace** (`src/orcamon/core/draft.py`): `write_replace(job, atoms, note, keywords=None, inhess=None) -> Replace` (line 267). Its order: keywords/inhess applied (lines ~283–292), `_COORDS_RE` search and the `* xyz`/`* xyzfile` kind check (ending at line 302), the xyzfile geometry path check (lines 304–312), then the backups (`_copy_backup`, from line 315) and the writes. `write_draft`'s partial-geometry check is at lines 226–229: `n = job.system_atoms()`; `if n is not None and len(atoms) < n: raise DraftError(...)`. `Job.system_atoms()` (`src/orcamon/core/job.py:198`) is the largest of every count the job offers (log atoms, QM indices, the file geometry, the input's inline atoms and the count a `* xyzfile` announces), or None.

## Conventions

- Match the surrounding code: one-line comments where the reason is not obvious; docstrings say WHY.
- New tests go in the file the task names, use `check(...)` for every assertion, build their trees under `tempfile.TemporaryDirectory()` (or `_Tree()` / `_Remote()`), and are added to that file's `__main__` list right after the test named in the task.
- Expected values are the hand-derived ones written in this plan, never values copied from a run.
- Any environment variable or module attribute a test changes is restored in a `finally:`.
- No network access.

---

# Phase 1 — the three fixes

### FX1 — `clean` never selects a sibling job's files

**Why:** In a directory holding jobs `opt` and `opt_ts`, `orcamon clean opt --scratch --dry-run --json` lists `["opt_D00001.gbw", "opt_ts.gbw", "opt_ts.tmp", "opt_ts_D00001.gbw"]` (reproduced at `53d6a0c`): the `<stem>_` prefix rule in `inventory.scratch_files` (line 80) matches every stem that starts with `opt_`. `_refuse_if_running` checks only `opt`, so a running `opt_ts`'s scratch and its final wavefunction would be deleted.

**Depends on:** none.
**Files:** `src/orcamon/core/inventory.py`, `tests/test_orcamon.py`.

**Do:** (§ Decisions D2)
1. In `inventory.py`, import `stems_in` from `.discovery` at module level (`from .discovery import stems_in`; it is stdlib-only and does not import `inventory`, so there is no cycle).
2. In `scratch_files(directory, stem)`, before the scan, compute `stems = set(stems_in(Path(directory))) | {stem}`. In the loop, after the existing `startswith(dot) or startswith(underscore)` test passes, compute `owner = max((s for s in stems if name.startswith(s + ".") or name.startswith(s + "_")), key=len)` (never empty: `stem` itself matches) and skip the name when `owner != stem`. Update the docstring: a name belongs to the longest stem it starts with, so a sibling job whose stem extends this one (`<stem>_ts`) keeps its files, and this job never claims them.
3. In `tests/test_orcamon.py`, add `test_clean_leaves_a_sibling_jobs_files` right after `test_clean_removes_only_scratch` (and its call right after `test_clean_removes_only_scratch()` in `__main__`). Under `tempfile.TemporaryDirectory()` as `tmp`, make `d = Path(tmp) / "d"` holding: `opt.inp` and `opt_ts.inp`, both `"! B97-3c Opt\n* xyz 0 1\nH 0 0 0\n*\n"`; `opt.out` and `opt_ts.out`, both `_DONE + "\n"` (both jobs finished, so neither is refused); and the empty files `opt_D00001.gbw`, `opt_ts.gbw`, `opt_ts.tmp`, `opt_ts_D00001.gbw`. Use `base = ["--root", tmp, "--liveness", "mtime", "--no-cache"]`. Make exactly THREE `check(...)` assertions:
   - (1) `_json([*base, "clean", str(d / "opt.inp"), "--scratch", "--dry-run"])` gives exit 0 and `doc["files"] == ["opt_D00001.gbw"]`;
   - (2) `_json([*base, "clean", str(d / "opt_ts.inp"), "--scratch", "--dry-run"])` gives exit 0 and `doc["files"] == ["opt_ts.tmp", "opt_ts_D00001.gbw"]` (`opt_ts.gbw` is that job's final wavefunction and stays);
   - (3) `_orcamon([*base, "clean", str(d / "opt.inp"), "--scratch", "--yes"])` exits 0, `opt_D00001.gbw` is gone, and `opt_ts.gbw`, `opt_ts.tmp`, `opt_ts_D00001.gbw`, `opt.inp`, `opt_ts.inp` all still exist.

**If unsure:** if `stems_in` does not list `opt_ts` because `looks_like_orca_input` rejects the test input, stop and report what it requires — do not loosen `stems_in`. Pass each job as its `.inp` path (as above): a directory holding two jobs is ambiguous as a JOB argument.

**Acceptance:**
- `cd /home/madsr2d2/dev/orcamon && HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_fx/xdg XDG_STATE_HOME=/tmp/orcamon_fx/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)`; the count rises by exactly the **3** checks this task adds, to **581** `pass`.
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **427** `pass` (unchanged).
- `test_clean_removes_only_scratch` and `test_the_core_needs_only_the_standard_library` still pass unchanged.

---

### FX2 — `derive`, `clean` and `files` refuse a remote root

**Why:** `REMOTE_REFUSED` (`commands.py:50`) is `{"edit", "check", "run", "stop"}`. On `--root HOST:PATH` the commands run against a local mirror that keeps only each stem's `.inp`, `.out` and `.xyz` (`remote_helper.listing`): `derive` writes a job into the mirror that never reaches the remote machine, `clean` finds no scratch there (the remote disk stays full), and `files` describes the mirror instead of the job directory. `edit`, the other job-writing command, is already refused.

**Depends on:** none.
**Files:** `src/orcamon/cli/commands.py`, `src/orcamon/SKILL.md`, `tests/test_orcamon.py`.

**Do:** (§ Decisions D3)
1. In `commands.py` line 50, set `REMOTE_REFUSED = frozenset({"edit", "check", "run", "stop", "derive", "clean", "files"})`. Add a one-line comment above it: the mirror holds only inputs, outputs and `.xyz` files, so a command that writes a job or reads its other files cannot answer from it.
2. In `src/orcamon/SKILL.md` (`## Other rules`, line ~341), change the sentence to name all seven: "`orcamon edit`, `orcamon derive`, `orcamon check`, `orcamon run`, `orcamon stop`, `orcamon clean` and `orcamon files` refuse on a remote root for now." Keep the rest of the bullet. Inline backticks only — no fenced block.
3. In `tests/test_orcamon.py`, add `test_derive_clean_and_files_refuse_a_remote_root` right after `test_commands_answer_on_a_remote_root` (and its call right after `test_commands_answer_on_a_remote_root()` in `__main__`). With `_Remote() as t`: `R = ["--root", t.spec, "--liveness", "mtime"]`, `tmp = t.root.parent`; write the empty file `t.root / "opt_done" / "job_D00009.gbw"`. Make exactly THREE `check(...)` assertions:
   - (1) `_orcamon([*R, "derive", "opt_done", "--no-focus", "--draft", str(tmp / "drv")])` exits 2, stderr contains `works only on a local root`, and `tmp / "drv"` does not exist;
   - (2) `_orcamon([*R, "clean", "opt_done", "--scratch", "--yes"])` exits 2, stderr contains `works only on a local root`, and `t.root / "opt_done" / "job_D00009.gbw"` still exists;
   - (3) `_orcamon([*R, "files", "opt_done"])` exits 2 and stderr contains `works only on a local root`.

**If unsure:** if the existing assertion "edit, check, run and stop refuse a remote root, and write nothing" (line 6259) names the set in a way that would need editing, leave it alone — it still holds for those four. If `test_the_skill_names_every_command` or `test_the_skill_is_general` fails after the skill edit, the sentence has a typo in a command name; fix the sentence, not the test.

**Acceptance:**
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_fx/xdg XDG_STATE_HOME=/tmp/orcamon_fx/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)`; the count rises by exactly the **3** checks this task adds, to **584** `pass`.
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **427** `pass`.
- `test_commands_answer_on_a_remote_root` passes unchanged.

---

### FX3 — a replace refuses a partial geometry

**Why:** `draft.write_draft` refuses a geometry with fewer atoms than the system (`draft.py:226-229`), but `write_replace` (line 267) has no such check, so `derive --replace` or `edit --replace` on a point that holds only part of the system (a multilayer log that printed only its QM block) overwrites the seed's whole-system geometry. The `.bak` copies make it recoverable, but nothing should be written at all.

**Depends on:** none.
**Files:** `src/orcamon/core/draft.py`, `tests/test_monitor.py`.

**Do:** (§ Decisions D4)
1. In `draft.py::write_replace`, immediately after the `* xyz`/`* xyzfile` kind check (the `raise DraftError(... "a draft replaces only ...")` ending at line 302) and BEFORE the `geometry`/backup code, add:
   ```python
   n = job.system_atoms()
   if n is not None and len(atoms) < n:
       raise DraftError(f"the geometry has {len(atoms)} atoms but the system has {n}: "
                        "a replace needs the whole system's geometry")
   ```
2. In `tests/test_monitor.py`, add `test_a_replace_refuses_a_partial_geometry` right after `test_a_draft_takes_new_keywords` (and its call right after `test_a_draft_takes_new_keywords()` in `__main__`, line 4148). Import `DraftError`, `write_replace` and `xyz_text` from `orcamon.core.draft` inside the test. Under `tempfile.TemporaryDirectory()` as `tmp`, with `root = Path(tmp)` and the 5-atom `F` from § Facts: make `root / "r"` holding `job.inp` = `"! B97-3c Opt\n* xyzfile 0 1 seed.xyz\n"` and `seed.xyz` = `xyz_text(F, "seed")`; `job = Job(root / "r", "job", root)`; `job.refresh(Liveness(None, "mtime"))`; record both files' text. Call `write_replace(job, F[:2], "n")` inside `try/except DraftError as error`. Make exactly TWO `check(...)` assertions:
   - (1) the error's text is exactly `"the geometry has 2 atoms but the system has 5: a replace needs the whole system's geometry"`;
   - (2) `job.inp` and `seed.xyz` are unchanged, and neither `job.inp.bak` nor `seed.xyz.bak` exists.

**If unsure:** if `job.system_atoms()` returns something other than 5 for this job, stop and report the value — do not change the expected text.

**Acceptance:**
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)`; the count rises by exactly the **2** checks this task adds, to **429** `pass`.
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_fx/xdg XDG_STATE_HOME=/tmp/orcamon_fx/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)` with **584** `pass` (unchanged by this task).
- `test_derive_replaces_the_seed_in_place` and `test_edit_replaces_the_seed_in_place` pass unchanged.

---

## Out of scope

1. The rest of the WF run's backlog: the README follow-up (D19 of the WF plan), the two flaky tests, WF12's leftover warning in `write_replace`, the missing `next` key in `edit --replace`'s JSON, the `files` help's "the newest", `human_bytes` rounding, "1 atoms" wording, the skill's derive-section placement, and a stale pidfile after a manual rerun.
2. Changing `run` so that it accepts an input whose `InHessName` file is missing (WF6 made `run` refuse it through the shared input check; it stays that way).
3. Mirroring scratch files so that `files`/`clean` could work on a remote root.
4. Any check of a sibling job's liveness in `clean` (D2 makes it unnecessary).

## Progress template

```markdown
# Fixes from the agent-workflow run review (FX1–FX3) — Progress

Plan: `docs/plans/PLAN_ORCAMON_WORKFLOW_FIXES.md`. Branch `master` from `master` (`53d6a0c`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| FX1 clean skips a sibling's files | TODO | | | |
| FX2 remote root refuses derive, clean, files | TODO | | | |
| FX3 replace refuses a partial geometry | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (427 pass) | 0 failure(s) (578 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
