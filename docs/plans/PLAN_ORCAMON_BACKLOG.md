# orcamon — the agent-workflow backlog (BL1–BL8)

**Written:** 2026-10-04. **Verified against:** `master` at `8afb046` (the end of the FX1–FX3 run; every file, line and signature below was read there; suite counts 429/584 were measured there).
**Branch:** `master` (the agents commit straight to `master`, per `CLAUDE.md`).
**Progress file:** `docs/plans/PLAN_ORCAMON_BACKLOG_PROGRESS.md` (template at the end).

This plan clears the backlog the WF1–WF12 and FX1–FX3 runs left: two wrong or missing `--rerun` hints in `derive`/`edit --replace`, a warning `derive --replace --inhess` should not print, three wording slips, the two flaky tests, the skill's `derive` text sitting in the middle of `edit`'s, and the README, which has not caught up with any of the new commands. **The goal a deviation must still meet:** every JSON value and message says what is true, the suite passes without reruns, and the README and skill describe `files`, `derive`, `clean`, `--replace`, `--inhess`, the Hessian checks, schema 4 and pidfile liveness as they now work — with no existing test assertion changed except the one timing test BL4 names.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer and report tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` | 429 `pass` lines, last line `0 failure(s)` | ~1 s |
| CLI, TUI and skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_bl/xdg XDG_STATE_HOME=/tmp/orcamon_bl/state .venv/bin/python tests/test_orcamon.py` | 584 `pass` lines, last line `0 failure(s)` | ~90 s; give the bash call a timeout of at least 300000 ms |

Count `pass` lines with `<command> | grep -c '^  pass'`. Each task states the count it must end at.

Every task runs both commands, with the stated environment variables. `tests/test_monitor.py` and `tests/test_orcamon.py` are the whole suite.

A new test is invisible until its name is added to the explicit list in `if __name__ == "__main__":` at the bottom of the file it lives in. Every task that adds a test must add its call to that list.

The two files never define the same top-level name; a fixture both need lives in `tests/test_monitor.py` and `tests/test_orcamon.py` imports it.

Until BL4 and BL5 are done, two tests are known to flake under CPU load: the `test_monitor.py` render-time check "140 atoms at 940x900 in under 250 ms" and a `NoMatches: No nodes match '#geometry'` traceback during a TUI test. If one of them, and only one, fails before its task is done, rerun the suite once on its own and say so in the progress note. After BL4 and BL5, a failure of either is a real failure.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- the measured baseline differs from `429`/`584` (`test_monitor`/`test_orcamon`) for a reason other than this plan's own earlier tasks (report the measured counts);
- a hand-derived expected value in this plan does not hold after the change is implemented as written (report the measured value; do not change the expected value or the design to make it pass);
- an existing test fails and the fix would mean changing that test's assertion, expected value or tolerance — the ONLY exception is `test_the_renderer_is_fast_enough`, whose procedure BL4 changes (its 250 ms bound stays);
- a README edit would remove any text an existing docs test reads (`test_the_docs_name_xtb_and_crest`: `## xtb and CREST`, `no_log`, `"schema": 2`; `test_the_docs_name_group_selection`: `## Selecting groups of atoms`, `orcamon select`, `--clean-cuts`, `ctrl+click`, `focus --group`);
- the working tree has changes not made by this plan's tasks.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never edit `CLAUDE.md` or a progress file of another plan. The root `README.md` may be edited ONLY in BL7 and BL8.
- Never `git add -A`, `git add .` or `git commit -a`; stage the files the task lists, by path.
- Never push.
- Never add a new root `test_*.py` file; new tests go in `tests/test_monitor.py` or `tests/test_orcamon.py`.
- Never change an existing test's assertion, expected value or tolerance, except `test_the_renderer_is_fast_enough`'s procedure in BL4.
- Never add a dependency. `core` and `cli` import only the standard library at module level (`test_the_core_needs_only_the_standard_library`).
- Never put thesis paths, job names or chemistry names into orcamon's package code, its shipped skill or the README (`test_the_skill_is_general`).
- Never change a JSON document's key set except where a task says so: BL1 fixes the value of `derive --replace`'s `replace.next` and adds `next` to `edit --replace`'s `replace` object. No other key is added or removed; `REPORT_SCHEMA` stays 4.
- Never put an `orcamon …` line in a fenced block of `src/orcamon/SKILL.md` (`test_the_skill_examples_run` executes them).
- Never touch a real job: every test builds a synthetic tree under `tempfile.TemporaryDirectory()` (or `_Tree()`), and no task starts ORCA. Anything that would start the TUI sets `HERDR_ENV=0`.
- Never run `orcamon` against the user's cache or state: every manual command sets `XDG_CACHE_HOME` and `XDG_STATE_HOME` to `/tmp/orcamon_bl/`.

## Scope

**In scope:** the `--rerun` hint in `derive --replace` and `edit --replace` (BL1); `write_replace`'s warning about a Hessian `--inhess` replaced (BL2); `files`' help, `human_bytes` rounding and "1 atoms" (BL3); the renderer timing test (BL4); the TUI's unguarded `#geometry` lookups (BL5); the skill's `derive` section and pidfile note (BL6); the README's `--help` blocks (BL7) and prose (BL8); the tests for each.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | The agents bring the README up to date in this plan (BL7, BL8): the `--help` blocks are regenerated at `COLUMNS=90`, and the prose gains the new commands, schema 4 and pidfile liveness. | user, 2026-10-04 |
| D2 | `test_the_renderer_is_fast_enough` renders once untimed (warm-up: the first render costs ~1.1 s of one-off setup, measured 1163 ms against a steady ~126 ms) and then takes the fastest of FIVE timed renders. The 250 ms bound and the `frame_png` check are unchanged. | user, 2026-10-04 |
| D3 | The TUI's `#geometry` flake is fixed by guarding the lookups that can run when the pane is gone: `_check_focus` (a 0.5 s timer), `_publish_view` (every render) and `action_agent_back` each return early on `NoMatches`, as `cover_graphics`, `_geometry_title` and `_render_detail` already do. The flake did not reproduce in 25 stressed runs, but calling these three handlers after removing the pane raises the identical `NoMatches … on Screen(id='_default')` (prototyped at `8afb046`); a focus request left by an earlier test in the same process can reach `_check_focus`'s lookup. | user, 2026-10-04 |
| D4 | A stale pidfile (a job restarted by hand outside orcamon, where liveness cannot see it, reads `stopped`) is documented, not fixed: one sentence in the skill (BL6) and the README (BL8) says `liveness: pidfile` speaks only for the run `orcamon run` started. | user, 2026-10-04 |
| D5 | The `--rerun` hint names the job's label shell-quoted (`shlex.quote(job.label)`), in the text line and in the JSON `next` value alike: `orcamon run <quoted label> --rerun`. A label can hold spaces (the test tree's `B97-3c_XTB /pair/opt`). | planner, 2026-10-04 |
| D6 | The skill's `derive` paragraphs (the `derive`, `--inhess`, `--replace` and ask-rule paragraphs, `SKILL.md` lines 184–212) move, unchanged in wording, into a new section `## A new job from an existing one` placed immediately BEFORE `## Changing a geometry`, so `edit`'s flags read without interruption and `edit --replace`'s "the ask rule above" still points up. | planner, 2026-10-04 |
| D7 | The README's `{"schema": 2, ...}` envelope example stays as it is: `test_the_docs_name_xtb_and_crest` reads that literal, although commands emit `"schema": 1`. Correcting it needs a test change and is out of scope. | planner, 2026-10-04 |

## Facts (verified 2026-10-04)

**Environment.** `/home/madsr2d2/dev/orcamon/.venv/bin/python` is Python 3.12.3; orcamon is installed editable; Textual 8.2.8. The package is `src/orcamon/`. No ORCA job is running. No network is needed or allowed.

**Suite baseline.** `tests/test_monitor.py`: 429 `pass`, `0 failure(s)`. `tests/test_orcamon.py`: 584 `pass`, `0 failure(s)` (measured at `8afb046`).

**Test harness.**
- `tests/test_orcamon.py`: `check(label, ok, detail="")` (line 36); `_orcamon(argv) -> (code, stdout, stderr)` (line 323); `_json(argv) -> (code, doc|None, err)` (line 334) appends `--json` itself. `_DONE` (line 119) is `****ORCA TERMINATED NORMALLY****`; `_CONVERGED` (line 120); `_opt(cycles, energies, ...)` (line 155) is the optimisation-output helper `_tree` uses. `_Tree` (line 343) builds the synthetic tree, registers the `test` probe (`scan_running` alive), and its `t.args` are `["--root", <tree>, "--liveness", "test"]`.
- Tests to place new ones after, with their `__main__` lines: `test_input_reports_the_setup` (def line 1052, call line 7150), `test_the_command_palette_is_off` (2225 / 7172), `test_edit_replaces_the_seed_in_place` (4648 / 7201; it builds the inline 5-atom job `F` with `job.inp = "! B97-3c Opt\n* xyz 0 1\n" + atoms + "*\n"` and runs `edit <dir> --set-angle 0 1 3 90 --replace --yes --no-focus`), `test_the_docs_name_group_selection` (7110 / 7237).
- `tests/test_monitor.py`: imports `Job` (line 37) and `Liveness` (line 38) at module level; `test_a_draft_is_a_new_job_beside_the_old` (line 3450) calls the draft functions directly (`job = Job(dir, "job", root)`, `job.refresh(Liveness(None, "mtime"))`) with the 5-atom `F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0), ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]`; `test_a_replace_refuses_a_partial_geometry` is the last draft test; `test_the_renderer_is_fast_enough` is at line 1609 (called at line 4152).

**The `--rerun` hint** (`src/orcamon/cli/commands.py`, which imports `shlex`): `cmd_edit` (line 976) builds `doc["replace"] = {...}` at lines 1107–1116 with no `next` key; its text appends `the old {job.out_path.name} still describes the previous run: orcamon run {job.label} --rerun keeps it as {job.state.stem}.out.N and starts this one` when the output exists (~line 1124). `cmd_derive` (line 1187) emits `"next": "orcamon run <label> --rerun" if has_out else None` (line 1247) — the literal text `<label>`, a bug — and the same text line (~line 1258).

**Replace warnings** (`src/orcamon/core/draft.py`): `write_draft` skips the source's own `InHessName` file when `inhess` is given (lines 236–243: `replaced_hess = initial_hessian(text).get("file")` when its kind is `inhess`, and `if name == replaced_hess or name in named: continue`). `write_replace`'s scan (lines 334–346) has no such skip and warns `the input names {name}, which is beside the input and not backed up` for every quoted file beside the input.

**Wording.** `cli/__init__.py:128`: `files` help is `"a job directory's files grouped by kind: counts, bytes and the newest"` (the command reports no newest file). `inventory.py:116` `human_bytes(n)`: for each unit up to GB, `if value < 1024: return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"`, else `value /= 1024`; so `human_bytes(1048575)` is `"1024.0 kB"`. `commands.py:2000`: `out(f"frozen     {len(atoms)} atoms: {','.join(str(a) for a in atoms)}")`.

**TUI** (`src/orcamon/tui/app.py`, which imports `NoMatches` at line 15): `MonitorApp.compose` (line 2179) yields `#geometry`; `on_mount` (line 2190) sets `REFRESH_SECONDS` (3.0) and `FOCUS_CHECK_S` (0.5) intervals. `self.query_one("#geometry")` sites: 2214 (`on_mount`, fine), 2247 (`cover_graphics`, guarded), 2266 (`action_agent_back`, UNGUARDED), 2352 (`_check_focus`, UNGUARDED, reached when a pending focus request names a parsed job), 2413 (`_geometry_title`, guarded), 2819 (`_render_detail`, guarded), and `_publish_view` (line 2856) queries `#chart` and `#geometry` at lines 2865–2866 UNGUARDED. `App.query_one` searches the DEFAULT screen (`textual/app.py:941`), so a modal prompt does not hide the pane. `self._pending_focus` holds a focus request dict (`file`, `_since`); `self.jobs` are `Job`s with `.file` and `.parsed`.

**Skill** (`src/orcamon/SKILL.md`, 367 lines): `## Status` (line 43) ends with the pidfile sentence at lines ~56–58; `## Changing a geometry` (line 169) holds `edit`'s first paragraph (170–182), then the four derive paragraphs (184–212: "`orcamon derive SRC --draft DIR` makes a new job …", "To start an OptTS from a finished frequency job's Hessian …", "`--replace` overwrites SRC's own seed …", "Before making a new calculation from an existing job, ALWAYS ask …"), then `edit`'s `--set-angle`/`--draft`/`--replace` paragraph (214–) which says "the ask rule above applies".

**README** (`README.md`, 1404 lines): `## Status and attention flags` (line 54; the flag-code list at lines 67–69 ends `qm2_errors`, `no_log`), `## The JSON contract` (line 90; the key list at 99–110 has `hessian_done`, `hessian_total`; the schema history ends "schema 3 added `hessian_done` and `hessian_total` …" at 113–115), `## Liveness: is the job running?` (117), `## Jobs on another machine` (230; "**Read-only for now.** `orcamon edit`, `orcamon check`, `orcamon run` and `orcamon stop` exit 2 on a remote root" at 281–283), `## xtb and CREST` (345; "`check`, `run`, `stop`, `input`, `errors` and `edit --draft` need ORCA …" at 381–385), `## Changing a geometry` (389; `check`'s paragraph at 415–421), `## Selecting groups of atoms` (444), `## Running and stopping` (505), `## Command reference` (563): a top block from `orcamon --help` (567–630), then `### \`orcamon <cmd>\`` with its `--help` block for each command. At `8afb046` the blocks for `(top)`, `edit` and `tail` are stale and `files`, `derive`, `clean` have none. The `_orca_only` commands are `check`, `clean`, `derive`, `edit` (with `--draft`/`--replace`), `errors`, `input`, `run`, `stop`; `files` answers for every program. Registration order: `tui ls show files conv energies geom measure select edit derive check connectivity run stop clean connect view focus snapshot freqs input errors tail wait skill`.

**The README help-block check** (used by BL7 and BL8; prints one line per command, `same` or `STALE`/`MISSING`; run from the repository root):

```bash
cd /home/madsr2d2/dev/orcamon && COLUMNS=90 XDG_CACHE_HOME=/tmp/orcamon_bl/xdg XDG_STATE_HOME=/tmp/orcamon_bl/state .venv/bin/python - <<'EOF'
import os, re, subprocess
from pathlib import Path
readme = Path("README.md").read_text().split("\n")
blocks, cur, i = {}, None, 0
while i < len(readme):
    line = readme[i]
    m = re.match(r"^### `orcamon (\S+)`", line)
    if m: cur = m.group(1)
    if line.startswith("## Command reference"): cur = "(top)"
    if line == "```" and i + 1 < len(readme) and readme[i + 1].startswith("usage: orcamon") and cur:
        j = i + 1
        while readme[j] != "```": j += 1
        blocks[cur] = "\n".join(readme[i + 1:j]); i = j
    i += 1
env = dict(os.environ, COLUMNS="90")
def helptext(cmd):
    argv = [".venv/bin/python", "-m", "orcamon"] + ([] if cmd == "(top)" else [cmd]) + ["--help"]
    return subprocess.run(argv, capture_output=True, text=True, env=env).stdout.rstrip("\n")
from orcamon.cli import build_parser, subcommands
names = list(subcommands(build_parser()))
for c in ["(top)"] + names:
    print(("MISSING " if c not in blocks else "same    " if helptext(c) == blocks[c] else "STALE   ") + c)
order = [m.group(1) for m in re.finditer(r"^### `orcamon (\S+)`", "\n".join(readme), re.M)]
print("order   " + ("same" if order == names else f"DIFFERS {order}"))
EOF
```

## Conventions

- Match the surrounding code and prose: one-line comments where the reason is not obvious; docstrings say WHY; README and skill prose in the existing plain style.
- New tests go in the file the task names, use `check(...)` for every assertion, build their trees under `tempfile.TemporaryDirectory()` (or `_Tree()`), and are added to that file's `__main__` list right after the test named in the task.
- Expected values are the hand-derived ones written in this plan, never values copied from a run.
- Any environment variable or module attribute a test changes is restored in a `finally:`.
- No network access.

---

# Phase 1 — code

### BL1 — the `--rerun` hint names the real job

**Why:** `derive --replace --json` reports `"next": "orcamon run <label> --rerun"` — the literal `<label>` (`commands.py:1247`), so an agent that runs it gets "job not found". `edit --replace`'s JSON has no `next` at all (`commands.py:1107-1116`), though its text names the step. The text lines interpolate the label unquoted, which breaks for a label with a space.

**Depends on:** none.
**Files:** `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:** (§ Decisions D5)
1. In `commands.py`, add a module-level helper near `_refuse_if_running`: `def _rerun_hint(job: Job) -> str: return f"orcamon run {shlex.quote(job.label)} --rerun"`.
2. In `cmd_derive`'s replace branch, set the JSON value to `_rerun_hint(job) if has_out else None` and make the text line `f"the old {job.out_path.name} still describes the previous run: {_rerun_hint(job)} keeps it as {job.state.stem}.out.N and starts this one"`.
3. In `cmd_edit`'s replace branch, add `"next": _rerun_hint(job) if job.out_path.exists() else None` as the last key of `doc["replace"]` (lines 1107–1116), and use `_rerun_hint(job)` in its text line the same way.
4. In `tests/test_orcamon.py`, add `test_the_rerun_hint_names_the_job` right after `test_edit_replaces_the_seed_in_place` (call it right after `test_edit_replaces_the_seed_in_place()` in `__main__`). Under `tempfile.TemporaryDirectory()` as `tmp`, with `base = ["--root", tmp, "--liveness", "mtime", "--no-cache"]`, make exactly TWO `check(...)` assertions:
   - (1) directory `r`: `job.inp = "! B97-3c Opt\n* xyzfile 0 1 seed.xyz\n"`, `seed.xyz` with 3 atoms (`3\nseed\nO 0 0 0\nH 0 0 1\nH 0 1 0\n`), `job.out = _opt(3, [-76.10, -76.20, -76.25]) + _CONVERGED + "\n" + _DONE + "\n"` (the job `test_derive_replaces_the_seed_in_place` uses); `_json([*base, "derive", str(Path(tmp) / "r"), "--replace", "--keywords", "! B97-3c Freq", "--yes", "--no-focus"])` exits 0 and `doc["replace"]["next"] == "orcamon run r --rerun"`;
   - (2) directory `e`: the inline 5-atom `F` job `test_edit_replaces_the_seed_in_place` builds, plus `job.out = _DONE + "\n"`; `_json([*base, "edit", str(Path(tmp) / "e"), "--set-angle", "0", "1", "3", "90", "--replace", "--yes", "--no-focus"])` exits 0 and `doc["replace"]["next"] == "orcamon run e --rerun"`.

**If unsure:** if `edit` on a job whose output holds only the termination line refuses or picks no geometry, stop and report the message — do not drop the output (the hint needs one).

**Acceptance:**
- `cd /home/madsr2d2/dev/orcamon && HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_bl/xdg XDG_STATE_HOME=/tmp/orcamon_bl/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)`; the count rises by exactly the **2** checks this task adds, to **586** `pass`.
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **429** `pass`.
- `grep -n "<label>" src/orcamon/cli/commands.py` prints nothing.

---

### BL2 — a replace with `--inhess` does not warn about the Hessian it replaced

**Why:** `write_draft` skips the source's own `InHessName` file in its quoted-file warnings when `--inhess` rewrites that line (`draft.py:236-243`); `write_replace`'s scan (`draft.py:334-346`) does not, so `derive --replace --inhess HJOB` warns about the very file it just stopped reading.

**Depends on:** none.
**Files:** `src/orcamon/core/draft.py`, `tests/test_monitor.py`.

**Do:**
1. In `draft.py::write_replace`, before its quoted-file scan, compute `replaced_hess` exactly as `write_draft` does (None unless `inhess` is given and `initial_hessian(text)` is an `inhess` dict; then its `file`), and skip `name == replaced_hess` in the loop. Better still, move the two-line computation into a small private helper `_replaced_hessian(text, inhess) -> str | None` and call it from both functions.
2. In `tests/test_monitor.py`, add `test_a_replace_with_inhess_does_not_warn_about_the_old_hessian` right after `test_a_replace_refuses_a_partial_geometry` (call it right after that test's call in `__main__`). Import `write_replace` and `xyz_text` from `orcamon.core.draft` inside the test. Under `tempfile.TemporaryDirectory()` as `tmp`, `root = Path(tmp)`: directory `root / "r"` with `job.inp = '! B97-3c OptTS\n%geom\n  inhess Read\n  InHessName "old.hess"\nend\n* xyzfile 0 1 seed.xyz\n'`, `seed.xyz = xyz_text(F, "seed")` (the 5-atom `F` of § Facts), and an `old.hess` (any text) beside it; directory `root / "h"` with `new.hess` (any text). `job = Job(root / "r", "job", root)`; `job.refresh(Liveness(None, "mtime"))`; `written = write_replace(job, F, "n", inhess=(root / "h" / "new.hess").resolve())`. Make exactly TWO `check(...)` assertions:
   - (1) no string in `written.warnings` contains `old.hess`;
   - (2) `(root / "r" / "job.inp").read_text()` contains the line `  InHessName "../h/new.hess"` and does not contain `old.hess`.

**Acceptance:**
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)`; the count rises by exactly the **2** checks this task adds, to **431** `pass`.
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_bl/xdg XDG_STATE_HOME=/tmp/orcamon_bl/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)` with **586** `pass`.

---

### BL3 — three wording slips: `files` help, `human_bytes`, "1 atoms"

**Why:** `files`' help promises "the newest", which the command never reports (`cli/__init__.py:128`); `human_bytes(1048575)` prints `1024.0 kB` instead of `1.0 MB` (`inventory.py:116`); `input` prints `frozen     1 atoms: 5` (`commands.py:2000`).

**Depends on:** none.
**Files:** `src/orcamon/cli/__init__.py`, `src/orcamon/core/inventory.py`, `src/orcamon/cli/commands.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. In `cli/__init__.py:128`, change the `files` help to `"a job directory's files grouped by kind: counts and bytes"`.
2. In `inventory.py::human_bytes`, move to the next unit when the ROUNDED value would print as 1024: for `B` keep `value < 1024`; for `kB`, `MB` and `GB` use `round(value, 1) < 1024`. Expected: `0 → "0 B"`, `1023 → "1023 B"`, `1024 → "1.0 kB"`, `1536 → "1.5 kB"`, `1048575 → "1.0 MB"`, `1048576 → "1.0 MB"`.
3. In `commands.py:2000`, print `atom` when the group holds one atom: `f"frozen     {len(atoms)} atom{'' if len(atoms) == 1 else 's'}: {...}"`.
4. In `tests/test_monitor.py`, add `test_human_bytes_rounds_into_the_next_unit` right after `test_the_renderer_is_fast_enough` (call it right after that test's call in `__main__`), importing `human_bytes` from `orcamon.core.inventory`, with exactly ONE `check(...)`: `[human_bytes(n) for n in (0, 1023, 1024, 1536, 1048575, 1048576)] == ["0 B", "1023 B", "1.0 kB", "1.5 kB", "1.0 MB", "1.0 MB"]`.
5. In `tests/test_orcamon.py`, add `test_input_names_one_frozen_atom` right after `test_input_reports_the_setup` (call it right after `test_input_reports_the_setup()` in `__main__`). Under `tempfile.TemporaryDirectory()` as `tmp`, write `job.inp` = `"! B97-3c Opt\n%geom\n  Constraints\n    { C 2 C }\n  end\nend\n* xyz 0 1\nO 0 0 0\nH 0 0 1\nH 0 1 0\nH 1 0 0\n*\n"` and run `_orcamon(["--root", tmp, "--liveness", "mtime", "--no-cache", "input", tmp])`. Exactly ONE `check(...)`: exit 0, stdout contains `frozen     1 atom: 2`, and does not contain `1 atoms`.

**Acceptance:**
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)`; the count rises by exactly **1**, to **432** `pass`.
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_bl/xdg XDG_STATE_HOME=/tmp/orcamon_bl/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)`; the count rises by exactly **1**, to **587** `pass`.
- `COLUMNS=90 .venv/bin/python -m orcamon files --help` no longer contains `newest`.

---

### BL4 — the renderer timing test warms up and takes the best of five

**Why:** `test_the_renderer_is_fast_enough` (`tests/test_monitor.py:1609`) times three renders and takes the fastest, but the first render carries ~1.1 s of one-off setup (measured at `8afb046`: `[1163, 126, 125, 125, 128, …]` ms), so only two warm runs decide a 250 ms bound with ~2× headroom. Under CPU load that flaked once in the WF run.

**Depends on:** none.
**Files:** `tests/test_monitor.py`.

**Do:** (§ Decisions D2)
1. In `test_the_renderer_is_fast_enough`, before the timed loop, render once untimed: `image = geometry_render.render(atoms, view, qm_atom_indices=qm, size_px=(940, 900))` with a one-line comment (the first render pays one-off setup, ~1 s, that a rotation never pays again).
2. Change the timed loop from `range(3)` to `range(5)`, and update the comment above `elapsed = min(runs)` to say "the FASTEST of five warm renders". Keep `elapsed < 250`, the check's label text, the detail string and the `frame_png` check exactly as they are.

**Acceptance:**
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **432** `pass` (unchanged).
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_bl/xdg XDG_STATE_HOME=/tmp/orcamon_bl/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)` with **587** `pass`.
- `git diff HEAD~1 -- tests/test_monitor.py` touches only `test_the_renderer_is_fast_enough`, and its `250` and `80 * 1024` bounds are unchanged.

---

### BL5 — the TUI never looks up a missing geometry pane

**Why:** In the WF run a TUI test printed `textual.css.query.NoMatches: No nodes match '#geometry' on Screen(id='_default')`, raised inside the app (Textual caught it; the suite went on). Three `#geometry` lookups already catch `NoMatches` (`cover_graphics`, `_geometry_title`, `_render_detail`); three do not — `_check_focus` (`app.py:2352`, on a 0.5 s timer), `_publish_view` (`app.py:2865-2866`, on every render) and `action_agent_back` (`app.py:2266`) — and any of them can run while the app shuts down.

**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:** (§ Decisions D3)
1. In `_check_focus`, wrap `geometry = self.query_one("#geometry")` in `try/except NoMatches: return` (the pending request stays in `self._pending_focus`; the next tick retries).
2. In `_publish_view`, wrap the `#chart` and `#geometry` lookups in one `try/except NoMatches: return` (nothing is written when the panes are gone).
3. In `action_agent_back`, wrap its `#geometry` lookup in `try/except NoMatches: return`.
4. In `tests/test_orcamon.py`, add `test_the_tui_survives_a_missing_geometry_pane` right after `test_the_command_palette_is_off` (call it right after that test's call in `__main__`). With `_Tree()` as `t`, run `MonitorApp(t.root, liveness="test", graphics="text", notify_mode="off")` through `app.run_test(size=(180, 50))` as `test_w_asks_for_the_keywords` does; wait (up to 5 s, `await pilot.pause(0.05)` steps) until `app.jobs` are all `parsed`; then `await app.query_one("#geometry").remove()` and `await pilot.pause(0.1)`. `job = next(j for j in app.jobs if j.label == "opt_done")`. Make exactly THREE `check(...)` assertions, each calling the handler inside `try/except Exception as exc` and asserting no exception was raised:
   - (1) `app._pending_focus = {"file": str(job.file), "_since": time.monotonic()}`; `app._check_focus()` raises nothing;
   - (2) `app._publish_view(job, None)` raises nothing;
   - (3) `app._back = ("opt_done", frozenset(), 0, None)` (so the action gets past its "nothing to go back to" return); `app.action_agent_back()` raises nothing.

   Without the fix each of the three raises `NoMatches: No nodes match '#geometry' on Screen(id='_default')` — the traceback the WF run saw (prototyped at `8afb046`), so each check fails before the change and passes after it.
   Restore nothing else; `_Tree` restores its environment.

**If unsure:** if `MonitorApp` takes different constructor arguments than above, copy them from `test_w_asks_for_the_keywords` (line ~2726). If removing `#geometry` makes Textual itself raise before the handlers are called, stop and report the traceback.

**Acceptance:**
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_bl/xdg XDG_STATE_HOME=/tmp/orcamon_bl/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)`; the count rises by exactly the **3** checks this task adds, to **590** `pass`.
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **432** `pass`.
- Every `self.query_one("#geometry")` in `app.py` other than the one in `on_mount` sits inside a `try` that catches `NoMatches`.

---

# Phase 2 — documentation

### BL6 — the skill's `derive` section and the pidfile note

**Why:** The four `derive` paragraphs sit inside `## Changing a geometry`, between `edit`'s first paragraph and its `--set-angle`/`--draft`/`--replace` paragraph (`SKILL.md:184-212`), so `edit`'s flags read in two halves. And a pidfile left by `orcamon run` can make a job restarted by hand elsewhere read `stopped`; the skill does not say so (§ Decisions D4).

**Depends on:** none.
**Files:** `src/orcamon/SKILL.md`.

**Do:** (§ Decisions D4, D6)
1. Cut the four paragraphs at `SKILL.md` lines 184–212 (from "`orcamon derive SRC --draft DIR` makes a new job …" through "… never pass `--replace` or `--yes` without their explicit yes.") and paste them, wording unchanged, under a new heading `## A new job from an existing one` inserted immediately BEFORE `## Changing a geometry`. Leave one blank line between paragraphs, as elsewhere.
2. After the pidfile sentence in `## Status` (lines ~56–58), add one sentence: `liveness: pidfile` speaks only for the run `orcamon run` started; if the person restarted the job some other way, ask them before reporting it stopped.
3. No `orcamon …` line goes into a fenced block.

**Acceptance:**
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_bl/xdg XDG_STATE_HOME=/tmp/orcamon_bl/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)` with **590** `pass` (unchanged; `test_the_skill_names_every_command`, `test_the_skill_examples_run` and `test_the_skill_is_general` pass).
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **432** `pass`.
- `grep -n "^## " src/orcamon/SKILL.md` lists `## A new job from an existing one` directly before `## Changing a geometry`, and `git diff HEAD~1 -- src/orcamon/SKILL.md` shows the four paragraphs moved with no word changed (`git diff HEAD~1 --color-moved=plain -- src/orcamon/SKILL.md` marks them as moved).

---

### BL7 — the README's `--help` blocks

**Why:** At `8afb046` the README's command reference has stale `--help` blocks for the top-level parser, `edit` and `tail`, and none for `files`, `derive` and `clean` (§ Facts, the README help-block check). `CLAUDE.md` pastes them at `COLUMNS=90`.

**Depends on:** BL3 (changes `files --help`).
**Files:** `README.md`.

**Do:** (§ Decisions D1)
1. Replace the top block under `## Command reference` with the exact output of `COLUMNS=90 .venv/bin/python -m orcamon --help`.
2. Replace the `edit` and `tail` blocks with the exact output of `COLUMNS=90 .venv/bin/python -m orcamon <cmd> --help`.
3. Add `### \`orcamon files\``, `### \`orcamon derive\`` and `### \`orcamon clean\`` sections, each with its `--help` block in the same fence style, in registration order: `files` after `show`, `derive` after `edit`, `clean` after `stop`.
4. Change nothing outside `## Command reference` in this task.

**Acceptance:**
- The README help-block check in § Facts prints `same` for every line, including `order   same`.
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_bl/xdg XDG_STATE_HOME=/tmp/orcamon_bl/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)` with **590** `pass`; `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` with **432** `pass`.
- `git diff HEAD~1 -- README.md` changes only lines below `## Command reference`.

---

### BL8 — the README's prose for the new workflow

**Why:** The README describes none of the WF1–WF12 work: no `files`, `derive`, `--inhess`, `--replace`, `clean`, `hessian_incomplete` flag, schema 4, `check`'s Hessian validation and estimates, pidfile liveness, or the commands now refused on a remote root.

**Depends on:** BL6 (the skill's section this mirrors), BL7.
**Files:** `README.md`, `tests/test_orcamon.py`.

**Do:** (§ Decisions D1, D4, D7) Edit the README prose only, in its plain style; the skill (`src/orcamon/SKILL.md`) is the source of wording where the two say the same thing.
1. `## Status and attention flags`: add `hessian_incomplete` to the flag-code list after `qm2_errors`, and one sentence: a numerical frequency calculation that did not finish raises `hessian_incomplete`; no frequencies were produced.
2. `## The JSON contract`: add `hessian_incomplete` to the key list after `hessian_total`, and after the schema-3 sentence add: schema 4 added `hessian_incomplete`, true when ORCA printed that the numerical frequency calculation is not complete. Do NOT change `{"schema": 2, ...}` (D7).
3. `## Liveness: is the job running?`: add a paragraph: a job `orcamon run` started records `<stem>.orca.pid` (pid, host, start time); when the probe cannot tell, that file decides and `show` says `liveness: pidfile` — a process that is gone, or a pid now used by another process, reads `stopped`, and a file from another host is ignored. Then the D4 sentence: it speaks only for the run `orcamon run` started; a job restarted some other way, where liveness cannot see it, can read `stopped`.
4. `## Jobs on another machine`, the "**Read-only for now.**" sentence: name `orcamon edit`, `orcamon derive`, `orcamon check`, `orcamon run`, `orcamon stop`, `orcamon clean` and `orcamon files`, and add that the mirror holds only inputs, outputs and `.xyz` files.
5. `## xtb and CREST`, the "need ORCA" sentence: add `derive` and `clean` to the commands that need ORCA, and `files` to those that answer for every program.
6. Add `## A new job from an existing one` immediately before `## Changing a geometry`, with the README counterparts of the skill's four paragraphs: `orcamon derive SRC --draft DIR` (keywords, point flags, check, focus), `--inhess HJOB`, `--replace` (`--yes`, refuses a running job, `.bak` kept from the first replace, `orcamon run JOB --rerun` next), and the rule that an agent asks the person before replacing a seed.
7. `## Changing a geometry`: in the `--set-angle`/`--draft` paragraph add the `edit --replace` sentence (as the skill's); extend `check`'s paragraph with the quoted `InHessName` validation and the seed/final numerical-Hessian estimates.
8. `## Running and stopping`: add a paragraph on `orcamon clean JOB --scratch` (`--dry-run` first, then `--yes`; only the job's own displaced-gradient, cosmo, gbw and tmp files; keeps input, output, Hessian, geometry and `<stem>.gbw`; refuses a job that may be running; a whole directory is never removed) and one sentence on `orcamon files JOB` (a directory's files counted and summed by kind, in place of `ls -l`/`du`).
9. In `tests/test_orcamon.py`, add `test_the_docs_name_the_job_workflow` right after `test_the_docs_name_group_selection` (call it right after that test's call in `__main__`), shaped like that test, with exactly TWO `check(...)` assertions:
   - (1) the README contains each of `## A new job from an existing one`, `orcamon derive`, `--inhess`, `--replace`, `orcamon clean`, `orcamon files`, `hessian_incomplete`, `schema 4` and `liveness: pidfile`;
   - (2) `skill.body()` contains `## A new job from an existing one` and `liveness: pidfile`.

**Acceptance:**
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_bl/xdg XDG_STATE_HOME=/tmp/orcamon_bl/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)`; the count rises by exactly the **2** checks this task adds, to **592** `pass` (`test_the_docs_name_xtb_and_crest` and `test_the_docs_name_group_selection` still pass).
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **432** `pass`.
- The README help-block check in § Facts still prints `same` for every line.
- `grep -n '"schema": 2' README.md` still finds the envelope example.

---

## Out of scope

1. Correcting the README's `{"schema": 2, ...}` envelope example to the `"schema": 1` commands emit (D7: a test reads the literal).
2. Detecting a stale pidfile in code (D4: documented only).
3. Finding the root cause of the `#geometry` traceback beyond guarding the lookups (D3).
4. The `stems_in` re-read on every `clean` (fine at the scale `clean` runs; dropped at the FX review).
5. Any new command or flag.

## Progress template

```markdown
# The agent-workflow backlog (BL1–BL8) — Progress

Plan: `docs/plans/PLAN_ORCAMON_BACKLOG.md`. Branch `master` from `master` (`8afb046`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| BL1 the --rerun hint names the job | TODO | | | |
| BL2 replace --inhess warning | TODO | | | |
| BL3 three wording slips | TODO | | | |
| BL4 renderer timing test | TODO | | | |
| BL5 TUI geometry-pane guards | TODO | | | |
| BL6 skill derive section and pidfile note | TODO | | | |
| BL7 README help blocks | TODO | | | |
| BL8 README prose | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (429 pass) | 0 failure(s) (584 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
