# orcamon — fixes from the session-friction review (FF1–FF8)

**Written:** 2026-10-07. **Verified against:** `master` at `3830cd6` (both suites run; FF1, FF2,
FF4, FF5 and FF6's source steps prototyped in a scratch worktree and run on a synthetic tree and,
read-only, on one real ORCA-DOCKER job).
**Branch:** `master` (this repo commits straight to `master`).
**Progress file:** `docs/plans/PLAN_ORCAMON_FRICTION_FIXES_PROGRESS.md` (template at the end).

A review of an agent session (`~/masterThesis/WORKFLOW_FRICTION_ANALYSIS.md`, reviewed 2026-10-07)
found four places where orcamon or its skill left the agent guessing:
- the agent paired ORCA-DOCKER's poses with the wrong structure numbers, because the pose file is
  sorted by energy and labels each frame in its comment;
- the agent looped `sleep` + `show` for 48 minutes, because the skill's waiting advice assumes a
  shell that can background a command and wake the agent;
- a `wait` that timed out said nothing about what had moved;
- a 47 kJ/mol jump between two scan steps went unremarked.

This plan:
- exposes an ORCA-DOCKER job's optimized poses as a path, by ORCA's own structure number;
- makes `wait`'s timeout say what moved;
- adds the largest step-to-step change to a scan's `energies`;
- rewrites the skill's waiting advice for shells that cannot background, and adds two short rules
  (ORCA modules first, methods named in full).

**The goal a deviation must still meet:**
- `--point N` on a DOCKER job means ORCA's structure N everywhere (`energies`, `geom`, `measure`,
  `focus`, the TUI);
- no `--json` key set or `REPORT_SCHEMA` changes;
- the skill tells an agent with no background-and-wake shell to end its turn rather than poll.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer, core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_ff/xdg XDG_STATE_HOME=/tmp/orcamon_ff/state XDG_CONFIG_HOME=/tmp/orcamon_ff/config .venv/bin/python tests/test_monitor.py` | 535 `pass` lines, last line `0 failure(s)` | ~2 s |
| CLI, TUI, skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_ff/xdg XDG_STATE_HOME=/tmp/orcamon_ff/state XDG_CONFIG_HOME=/tmp/orcamon_ff/config .venv/bin/python tests/test_orcamon.py` | 882 `pass` lines, last line `0 failure(s)` | ~2 min 20 s; give the bash call a timeout of at least 300000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_ff/xdg /tmp/orcamon_ff/state
/tmp/orcamon_ff/config`. Count `pass` lines by piping a command's output into `grep -c '^  pass'`.
Every task runs both commands. Each task's Acceptance gives the counts it must end at.

Every test builds a synthetic tree in a temporary directory and reads no real job; the CLI suite
sets `HERDR_ENV=0` because it starts the TUI. A new test function runs only if it is added to the
explicit list in the `if __name__ == "__main__":` block at the bottom of its file.

### Smoke checks

| What it shows | After task | Command (scratch only) | Expected | Time | Who |
|---|---|---|---|---|---|
| the real DOCKER job's poses read by ORCA's numbers | FF2 | see § Post-run verification | as listed there | ~5 s | planner |

### Post-run verification (planner, not an agent task)

After the run, the planner reads one finished ORCA-DOCKER job of the person's, read-only. No
program is started.
- Setup: a `PATH` whose first entry is a scratch directory holding guard scripts named `orca`,
  `crest` and `xtb`; each logs its call and exits 1.
- Run with the three `XDG_*` variables set to scratch directories, `--no-cache`, and
  `D=/home/madsr2d2/masterThesis/computational/acd_hoo_dock/orca_docker/job.inp`.
- The prototype produced every expected value below on 2026-10-07, and the guard log stayed
  empty.

| Command | Expected after the run |
|---|---|
| `.venv/bin/python -m orcamon --no-cache energies $D` | rows in the order `1, 4, 3, 2`; dE `+0.00`, `+11.00`, `+12.94`, `+20.43`; Einter `-14.62`, `-11.99`, `-11.53`, `-9.74`; then `dE from the lowest pose; Einter is ORCA's interaction energy in kcal/mol` and `job.docker.xyz is structure 1` |
| `.venv/bin/python -m orcamon --no-cache geom $D --point 4` | first line `133`, second line contains `structure 4 · E = -256.381602483 Eh` |
| `.venv/bin/python -m orcamon --no-cache show $D` | a line `DOCKER     lowest interaction energy -14.62 kcal/mol (structure 1)` |
| `.venv/bin/python -m orcamon --no-cache geom $D` | first line `133`, second line contains `job.docker.xyz` (unchanged by this plan) |

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a suite count (`pass` lines or `0 failure(s)`) differs from the task's Acceptance;
- a change would alter an existing `--json` key set or `REPORT_SCHEMA` (`test_report_keys_are_stable`);
- a test outside the ones a task's **Do** names would have to change;
- a fact in § Facts does not hold on the checkout (for example `_RESULT_FILE_RE` or the
  `_energies_path` footer dictionary is not as quoted).

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never read, write or run anything in the person's real job directories from a test or a task;
  tests build synthetic trees only. (§ Post-run verification is the planner's.)
- Never start, stop or signal ORCA, xtb or CREST.
- Never change `REPORT_SCHEMA` or an existing `--json` key set.
- Never define the same top-level name in both `tests/test_monitor.py` and
  `tests/test_orcamon.py`; a fixture both need lives in `test_monitor.py` and `test_orcamon.py`
  imports it.
- Never add a new root `test_*.py` file.
- Never put an `orcamon …` line in a fenced code block under `src/orcamon/skill/`
  (`test_the_skill_examples_run` executes them); keep the one fenced `orcamon wait JOB --until
  done` line that is already in `SKILL.md`.
- Never edit anything outside `/home/madsr2d2/dev/orcamon`.
- Never push.

## Scope

**In scope:** orcamon's parser, path builder, `energies`, `wait`, `--point` help, the TUI chart,
the shipped skill text, two skill evaluation scenarios and the README.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | This plan covers orcamon only. The thesis's `COMPUTATIONAL.md` Hessian-cost note and the shared agent-workflow decision policy are edited separately by the planner. | user, 2026-10-07 |
| D2 | No ETA in `show`: the CLI keeps no state, so it cannot time a Hessian started mid-run. Instead `wait`'s text timeout adds one line per job saying what moved during the wait. The `--json` timeout document is unchanged. | user, 2026-10-07 |
| D3 | An ORCA-DOCKER job's optimized pose set is a path of kind `"docker"`, like a CREST ensemble: `energies`, `--point N`, the `show`/`ls` summary and the TUI chart. A point's index is ORCA's structure number from the frame's comment, never its position in the file. Rows are in the file's order (ORCA writes it lowest energy first). No new command. | user, 2026-10-07 |
| D4 | Three small extras are in: a scan's largest step-to-step change in `energies` (text only); a skill paragraph on ORCA's own modules; a skill rule to name methods in full. | user, 2026-10-07 |
| D5 | ORCA's interaction energy is kept in ORCA's unit, kcal/mol, as the path point's monitor `Einter_kcal_mol`: the same number ORCA's `LOWEST INTERACTION ENERGY` line prints. dE is from the lowest Eopt, in kJ/mol like every other path. | planner, 2026-10-07 |
| D6 | The docked pose is the pose whose Eopt equals the docked-complex file's comment energy (within 1e-8 Eh) and whose atom count matches. It is the TUI's focus and is named in `energies`' footer. When none matches: focus 0, and no footer line. | planner, 2026-10-07 |
| D7 | `show`/`ls` summarise a DOCKER job from its `LOWEST INTERACTION ENERGY` line alone (`path_summary` may not read files): `DOCKER     lowest interaction energy -14.62 kcal/mol (structure 1)`; `ls` PROGRESS `best pose 1`. | planner, 2026-10-07 |
| D8 | The skill's waiting advice does not assume any one harness. If the shell can background a command and wake the agent, run `wait` that way. If not, report and end the turn. Never loop `sleep`. | planner, 2026-10-07 |
| D9 | The plan's branch is `master`, and the work commits straight to `master` (repo rule). The tree was clean at `3830cd6`. | planner, 2026-10-07 |

## Facts (verified 2026-10-07)

Header sha `3830cd6`. Suites run on this checkout with the commands in § Verification commands.

- **Suites, measured:** `tests/test_monitor.py` → 535 `pass` lines, `0 failure(s)`, ~1.4 s.
  `tests/test_orcamon.py` → 882 `pass` lines, `0 failure(s)`, ~2 min 18 s.
- **Prototype, measured:** FF1, FF2, FF5 and FF6's source steps as written below, applied in a
  scratch worktree of `3830cd6`, with no test changes. FF4's TUI change was driven headless on
  FF2's fixture, and gave the titles quoted in FF4. The suites on the prototype:
  - `tests/test_monitor.py` → 535 `pass`, `0 failure(s)`;
  - `tests/test_orcamon.py` → 881 `pass`, 1 failure: the scan check FF6 rewrites.
- **ORCA-DOCKER output, measured** (the real job in § Post-run verification, ORCA 6.1.1):
  - `job.out` holds, in this order:
    - `All preoptimized structures saved to:      job.docker.struc1.all.preoptimized.xyz` (line 328)
    - the table header `   Struc   Eopt       Interaction Energy       Time`
    - `All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz` (line 350)
    - `LOWEST INTERACTION ENERGY: -14.621521 kcal/mol (structure 1)` (line 353)
    - `The lowest energy structure was 1, with energy -256.385794.` (line 358)
    - `Docked structures saved to    job.docker.xyz` (line 359)
  - ORCA's manual example prints the lowest line with two spaces:
    `LOWEST INTERACTION ENERGY:  -4.968825 kcal/mol (structure 3)`.
  - `job.docker.struc1.all.optimized.xyz` has 4 frames of 133 atoms. They are **sorted by energy,
    not by structure number**; their comments, in file order:
    - `1 Eopt=-256.3857935402 (Eh) Einter=-14.621521 (kcal/mol)`
    - `4 Eopt=-256.3816024831 (Eh) Einter=-11.991592 (kcal/mol)`
    - `3 Eopt=-256.3808649233 (Eh) Einter=-11.528766 (kcal/mol)`
    - `2 Eopt=-256.3780127685 (Eh) Einter=-9.739012 (kcal/mol)`
  - `job.docker.xyz` is one frame of 133 atoms; its comment is the energy alone,
    `-256.3857935402`.
  - The pose regex in FF2 matched all four comments, and the lowest-line regex in FF1 matched
    both forms (`.venv/bin/python` on the real files).
- **`_RESULT_FILE_RE`, read:** `src/orcamon/core/parser.py`, the assignment starting
  `_RESULT_FILE_RE = re.compile(` (line 85). It is tried in `_feed_marker`
  (`m = _RESULT_FILE_RE.search(line)`, line 661), behind `_RARE_MARKERS_RE` (line 179), whose
  pattern already contains `saved to` and ends `r"|Number of link atoms"` (line 190).
  `validate.MARKER_CASES` (`src/orcamon/validate.py` line 64) is driven through `feed_text` by
  `validate.check_markers()`, which `tests/test_monitor.py` checks `== 0` (line 2342).
- **`JobState.reset_for_restart`, read:** resets every dataclass field that is not an identity
  field, by reading a fresh instance, so new fields need no reset code.
- **Path machinery, read (`src/orcamon/core/paths.py`):**
  - `PathPoint(kind, index, label, energy, de_kj_mol, atoms, monitors={}, energy_label=None,
    source="")`.
  - `PathView(kind, points, focus)`.
  - `reaction_path(job)` returns `_ensemble_path(job)` for CREST, then IRC, then
    `_neb_reaction_path(job)`.
  - `_frames(path)` returns `[(comment, atoms)]`, where atoms are `["O", 0.0, 0.0, 0.1]` lists.
  - `_stamp(path)` gives a file's identity.
  - `path_summary(state)` returns `(show line, ls progress)` and must not read files.
- **Consumers of path kinds, grep `view.kind\|PATH_MODES\|"ensemble"` over `src/`:**
  - `src/orcamon/cli/commands.py` `_energies_path`: line 505 `monitors = state.irc_monitors if
    view.kind == "irc" else []`; line 515 the footer dictionary
    `{"irc": …, "neb": …, "ensemble": …}[view.kind]` — **a KeyError for any new kind**; line 522
    `if label and view.kind != "ensemble":`.
  - `src/orcamon/tui/app.py` line 160 `PATH_MODES = ("irc", "neb", "ensemble")`, and the chart
    title branch `if mode == "irc": … elif mode == "neb": … else:` (lines 283–291).
  - Nothing else branches on a kind. `describe_point` (`report.py`) returns a `PathPoint`'s
    `label`; `steer.geometry_address` returns `["--point", str(index)]` for any `PathPoint`;
    `_requested_point` (`commands.py` line 677) uses the path only when `--point` is given, so
    `geom` with no flag still gives `job.docker.xyz`.
- **`--point` texts, grep `point needs\|IRC or NEB path, or a CREST`:**
  - `src/orcamon/cli/commands.py` line 637: the refusal `"--point needs an IRC, an NEB or a
    finished CREST ensemble; "` + `"this job has none"`. Tests at `tests/test_orcamon.py` lines
    912 and 4518 assert the substring `--point needs an IRC, an NEB or a finished CREST ensemble`.
  - `src/orcamon/cli/__init__.py` line 43 `POINT_HELP`.
  - `README.md`: nine pasted `--point N` help paragraphs, one in each of the `geom`, `measure`,
    `select`, `edit`, `derive`, `build`, `connectivity`, `focus` and `snapshot` sections.
    § Conventions gives the script that checks them; it prints `stale: none` at base.
- **`wait`, read (`commands.py`):** `cmd_wait` keeps `first: dict[int, JobReport]`, the first
  report of each job. On timeout it calls `_wait_timeout(args, jobs, reports, use_cache)`, which
  prints `timed out after … s waiting for --until …` and, per job,
  `f"  {r.status:<9} {_progress(r):<14} {r.label}"`. `_progress(r)` gives `cyc 98/400`,
  `step 3/16·7`, a path's progress, or `-`.
- **`energies` on a scan, read:** the text branch `elif mode == "scan":` prints a header and one
  row per step; the row dicts carry `step` and `energy_eh`. The `scan_profile` fixture (`_Tree`,
  `tests/test_orcamon.py` line 375) is three steps:
  `(1.0, -100.000), (1.5, -99.990), (2.0, -99.995)`. `test_the_other_commands_answer_boundedly`
  asserts `len(lines) == 4` for its text (line 1156).
- **The DOCKER fixture, read:** `_docker_job(root)` (`tests/test_orcamon.py` line 683) writes
  `job.inp`, `host.xyz` (4 C), `guest.xyz` (2 O), `job.docker.xyz` (6 atoms, comment `docked`)
  and a `job.out` with the three saved-to lines and `_DONE`. Only
  `test_a_docker_job_shows_the_docked_complex` uses it.
- **Hand-derived values** (`EH_TO_KJ_PER_MOL = 2625.4996394799`): 0.005 Eh = `+13.13` kJ/mol;
  0.010 Eh = `+26.25` kJ/mol; −0.005 Eh = `-13.13` kJ/mol.
- **Skill tests, read:**
  - `test_the_skill_names_every_command` takes every `` `orcamon <word> `` in backticks as a
    command, and every one must exist.
  - `test_the_skill_is_general` refuses `masterThesis`, `computational/C`, `C8_`, `orca_io`,
    `homelab`.
  - `test_the_skill_follows_the_authoring_guide`: `SKILL.md` ≤ 300 lines (209 now); every file
    ≤ 500 lines; a file over 100 lines opens with `## Contents` (`monitoring.md` 70,
    `new-jobs.md` 78 now).
- **The ORCA install, measured:** the `orca` binary at `/home/madsr2d2/orca_6_1_1` contains the
  strings `DOCKER`, `GOAT` and `SOLVATOR`.

## Conventions

- Standard library only in `core/` and `cli/` at module level; the TUI's dependencies stay in
  `tui/`. Tests use `check("phrase", condition, detail)` and print `pass`/`fail`.
- Line numbers here are as of `3830cd6` and are given beside a name or a quoted line; they move
  once a task edits the file.
- New tests go in the existing suites and must be added to the bottom `__main__` list.
- README `--help` blocks are pasted at `COLUMNS=90`. The check that every `--point` paragraph
  matches the parser, run from `/home/madsr2d2/dev/orcamon`:

  ```bash
  .venv/bin/python - <<'EOF'
  import os, re, subprocess
  readme = open("README.md", encoding="utf-8").read()
  bad = []
  for cmd in "geom measure select edit derive build connectivity focus snapshot".split():
      out = subprocess.run([".venv/bin/python", "-m", "orcamon", cmd, "--help"], capture_output=True,
                           text=True, env={**os.environ, "COLUMNS": "90"}).stdout.splitlines()
      i = next(k for k, l in enumerate(out) if l.startswith("  --point N"))
      j = next(k for k in range(i + 1, len(out)) if re.match(r"^  -", out[k]))
      if "\n".join(out[i:j]) not in readme:
          bad.append(cmd)
  print("stale:", " ".join(bad) if bad else "none")
  EOF
  ```

---

# Phase 1 — ORCA-DOCKER poses as a path

### FF1 — parser reads the DOCKER pose file and lowest interaction energy

**Why:** an ORCA-DOCKER job's optimized poses live in the file its `All optimized structures saved
to` line names. Their ranking is in the `LOWEST INTERACTION ENERGY … (structure N)` line. The
parser keeps only the last saved-to file (`result_geometry_file`, which ends as `job.docker.xyz`),
so nothing downstream can find the pose set (§ Facts, ORCA-DOCKER output).
**Depends on:** none.
**Files:** `src/orcamon/core/parser.py`, `src/orcamon/validate.py`, `tests/test_monitor.py`.

**Do:**
1. In `src/orcamon/core/parser.py`, directly after the `_RESULT_FILE_RE = re.compile(…)`
   statement, add:
   ```python
   # ORCA-DOCKER's optimized pose set, and the lowest interaction energy it
   # found with ORCA's own number for that structure:
   #     All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz
   #     LOWEST INTERACTION ENERGY: -14.621521 kcal/mol (structure 1)
   _DOCKER_POSES_RE = re.compile(r"All optimized structures saved to\s*:?\s*(\S+)")
   _DOCKER_LOWEST_RE = re.compile(
       r"LOWEST INTERACTION ENERGY:\s*(-?\d+\.\d+)\s*kcal/mol\s*\(structure\s+(\d+)\)")
   ```
2. In `_RARE_MARKERS_RE`, change the last alternative `r"|Number of link atoms"` to
   `r"|Number of link atoms|LOWEST INTERACTION ENERGY"`.
3. In `JobState`, directly after `result_geometry_file: str | None = None`, add:
   ```python
   # An ORCA-DOCKER job's optimized pose set (the last `All optimized
   # structures saved to` line) and its `LOWEST INTERACTION ENERGY` line:
   # the energy in kcal/mol and ORCA's structure number.
   docker_poses_file: str | None = None
   docker_lowest_ie_kcal: float | None = None
   docker_lowest_structure: int | None = None
   ```
4. In `_feed_marker`, directly after the block
   `m = _RESULT_FILE_RE.search(line)` / `if m:` / `self.result_geometry_file = m.group(1)`, add:
   ```python
   m = _DOCKER_POSES_RE.search(line)
   if m:
       self.docker_poses_file = m.group(1)

   m = _DOCKER_LOWEST_RE.search(line)
   if m:
       self.docker_lowest_ie_kcal = float(m.group(1))
       self.docker_lowest_structure = int(m.group(2))
   ```
5. In `src/orcamon/validate.py` `MARKER_CASES`, directly after the entry whose line is
   `"All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz"`, add two
   entries:
   ```python
   ("All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz",
    lambda s: s.docker_poses_file == "job.docker.struc1.all.optimized.xyz"),
   ("LOWEST INTERACTION ENERGY:  -4.968825 kcal/mol (structure 3)",
    lambda s: s.docker_lowest_ie_kcal == -4.968825 and s.docker_lowest_structure == 3),
   ```
6. In `tests/test_monitor.py` `test_the_last_result_file_orca_names_wins`, after the check
   `"the last saved-to line wins, so the docked complex is read"`, feed a fresh state the four
   lines below and add two checks:
   - `"the optimized pose set is kept beside the docked complex"`:
     `state.docker_poses_file == "job.docker.struc1.all.optimized.xyz"` and
     `state.result_geometry_file == "job.docker.xyz"`;
   - `"the lowest interaction energy and ORCA's structure number are read"`:
     `state.docker_lowest_ie_kcal == -14.621521` and `state.docker_lowest_structure == 1`.

   ```
   All preoptimized structures saved to:      job.docker.struc1.all.preoptimized.xyz
   All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz
   LOWEST INTERACTION ENERGY: -14.621521 kcal/mol (structure 1)
   Docked structures saved to    job.docker.xyz
   ```

**Acceptance:**
- `tests/test_monitor.py`: 537 `pass` lines, last line `0 failure(s)` (the two new checks; the
  `MARKER_CASES` entries are covered by the existing `validate.MARKER_CASES all read` check).
- `tests/test_orcamon.py`: 882 `pass` lines, last line `0 failure(s)`.
- `git diff` touches only the three files named in **Files**.

### FF2 — a DOCKER pose set is a path: `energies`, `--point`, `show`

**Why:**
- D3 and D5–D7.
- The pose file is sorted by energy and names each frame's structure in its comment (§ Facts).
  An agent that numbered frames by position reported the wrong pose as ORCA's structure 4.
- A path gives `energies` one row per pose, and gives `--point N` ORCA's structure N to `geom`,
  `measure`, `select`, `edit`, `derive`, `build`, `connectivity`, `focus` and `snapshot`, with
  no per-command code.
**Depends on:** FF1.
**Files:** `src/orcamon/core/paths.py`, `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. In `src/orcamon/core/paths.py`, give `PathView` two defaulted fields after `focus`:
   ```python
   # An ORCA-DOCKER pose set only: ORCA's structure number of the pose the
   # docked-complex file holds, and that file's name; None when no pose
   # matched it.
   docked: int | None = None
   docked_file: str | None = None
   ```
2. In `reaction_path`, directly after the CREST branch's `return _ensemble_path(job)` and before
   `backward = state.irc_rows.get("backward", [])`, add:
   ```python
   if state.docker_poses_file:
       view = _docker_path(job)
       if view is not None:
           return view
   ```
3. Directly above `def path_summary(state)`, add `_DOCKER_POSE_RE` and `_docker_path`:
   - The regex, with a comment quoting `4 Eopt=-256.3816024831 (Eh) Einter=-11.991592 (kcal/mol)`:
     `_DOCKER_POSE_RE = re.compile(r"^\s*(\d+)\s+Eopt=(-?\d+\.\d+)\s*\(Eh\)\s+Einter=(-?\d+\.\d+)")`.
   - `_docker_path(job) -> PathView | None`, with a docstring saying what D3 and D6 say. It does
     the following:
     - `name = state.docker_poses_file`; `frames = _frames(state.path / name)`; return None when
       `frames` is empty.
     - `docked_name = state.result_geometry_file`, set to None when it is None or equal to
       `name`.
     - Signature `(_stamp(poses file), _stamp(docked file) or None)`. Return the cached view
       when `job.path_view` holds that signature, as `_ensemble_path` does.
     - Walk the frames in file order. Stop at the first comment that `_DOCKER_POSE_RE.match` does
       not match, or whose structure number was already seen. Each match gives
       `(n, eopt, einter, atoms)`. Return None when there are no poses.
     - `lowest = min(eopt)`. One point per pose: `PathPoint(kind="docker", index=n,
       label=f"structure {n}", energy=eopt, de_kj_mol=(eopt - lowest) * EH_TO_KJ_PER_MOL,
       atoms=atoms, monitors={"Einter_kcal_mol": einter}, source=name)`.
     - Focus (D6): if the docked file has a first frame, take the first float in its comment
       (`re.search(r"-?\d+\.\d+", comment)`). The first point with `abs(point.energy - that)
       < 1e-8` and the same atom count is the focus, and `docked = point.index`. Otherwise
       `focus = 0` and `docked = None`.
     - Return `PathView("docker", points, focus, docked, docked_name if docked is not None
       else None)`, after storing `job.path_view = (signature, view)`.
4. In `path_summary`, directly after the CREST branch (its final `return None`) and before
   `backward = state.irc_rows.get("backward", [])`, add:
   ```python
   if state.docker_lowest_structure is not None:
       n = state.docker_lowest_structure
       return (f"DOCKER     lowest interaction energy {state.docker_lowest_ie_kcal:.2f} "
               f"kcal/mol (structure {n})", f"best pose {n}")
   ```
5. In `src/orcamon/cli/commands.py` `_energies_path`:
   - The monitors line becomes:
     ```python
     monitors = (state.irc_monitors if view.kind == "irc"
                 else ["Einter_kcal_mol"] if view.kind == "docker" else [])
     ```
   - Add to the footer dictionary the entry
     `"docker": "dE from the lowest pose; Einter is ORCA's interaction energy in kcal/mol"`.
   - Directly after `out(footer)`, add
     `if view.kind == "docker" and view.docked is not None: out(f"{view.docked_file} is structure {view.docked}")`.
   - Change `if label and view.kind != "ensemble":` to
     `if label and view.kind not in ("ensemble", "docker"):`.
   - Update the docstring to name the DOCKER pose set.
6. In `tests/test_orcamon.py`, extend `_docker_job(root)`; it keeps its other files and its
   docstring gains one sentence about the pose file.
   - `job.docker.xyz`: same 6 atoms, comment `-10.0100000000` instead of `docked`.
   - New `job.docker.struc1.all.optimized.xyz`: three 6-atom frames in this order. Each has the
     4 host C lines of `host.xyz`, then two O lines.

     | frame | comment | O lines |
     |---|---|---|
     | 1 | `2 Eopt=-10.0100000000 (Eh) Einter=-5.000000 (kcal/mol)` | `O 0.0 0.0 5.0`, `O 0.0 0.0 6.4` |
     | 2 | `3 Eopt=-10.0050000000 (Eh) Einter=-3.000000 (kcal/mol)` | `O 0.0 0.0 7.0`, `O 0.0 0.0 8.4` |
     | 3 | `1 Eopt=-10.0000000000 (Eh) Einter=-1.000000 (kcal/mol)` | `O 0.0 0.0 9.0`, `O 0.0 0.0 10.4` |

   - `job.out`: insert `LOWEST INTERACTION ENERGY: -5.000000 kcal/mol (structure 2)\n` after
     the `All optimized structures saved to` line.
7. Add `test_a_docker_job_is_a_path_of_poses()` to `tests/test_orcamon.py`, right after
   `test_a_docker_job_shows_the_docked_complex`, and to the `__main__` list right after it. It
   prints `"\nORCA-DOCKER: the poses are a path, numbered as ORCA numbers them"`. With `_Tree()`
   and `_docker_job(t.root / "docker")` it makes four checks:
   - `"energies --json lists the poses in file order by ORCA's numbers, dE from the lowest"`:
     `t.json("energies", "docker")` has `mode == "docker"` and points `[2, 3, 1]`. dE is
     `[0.0, 13.1275, 26.255]`, each within 1e-3. `monitors["Einter_kcal_mol"]` is
     `[-5.0, -3.0, -1.0]`.
   - `"the text names the docked structure and the unit of Einter"`:
     `t.run("energies", "docker")` exits 0. Its last two lines are
     `dE from the lowest pose; Einter is ORCA's interaction energy in kcal/mol` and
     `job.docker.xyz is structure 2`. The line for structure 3 contains `+13.13` and `-3.00`.
   - `"geom --point 3 is ORCA's structure 3, not the third frame"`:
     `t.json("geom", "docker", "--point", "3")` gives `point.source ==
     "job.docker.struc1.all.optimized.xyz"`, `point.energy_eh == -10.005` and
     `atoms[4] == ["O", 0.0, 0.0, 7.0]`. Text `t.run("geom", "docker", "--point", "3")` has
     `structure 3` in its second line.
   - `"show summarises the lowest interaction energy"`: `t.run("show", "docker")` contains
     `DOCKER     lowest interaction energy -5.00 kcal/mol (structure 2)`.

**If unsure:** if `t.json`/`t.run` take arguments differently from
`test_a_docker_job_shows_the_docked_complex`, follow that test's usage.

**Acceptance:**
- `tests/test_orcamon.py`: 886 `pass` lines, last line `0 failure(s)`.
  `test_a_docker_job_shows_the_docked_complex` passes unchanged: `geom docker` still gives 6
  atoms from `job.docker.xyz`.
- `tests/test_monitor.py`: 537 `pass` lines, last line `0 failure(s)`.
- `git diff` adds no key to any `--json` document; `"monitors"` is an existing row key.

### FF3 — `--point` help, its refusal and the README name the DOCKER pose set

**Why:** `--point`'s help and its refusal list IRC, NEB and CREST only, so neither an agent nor a
person reading `--help` learns that `--point N` names ORCA's DOCKER structure N (§ Facts,
`--point` texts).
**Depends on:** FF2.
**Files:** `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `README.md`,
`tests/test_orcamon.py`.

**Do:**
1. In `src/orcamon/cli/__init__.py`, set `POINT_HELP` to:
   ```python
   POINT_HELP = ("a point on an IRC or NEB path, a CREST ensemble or an ORCA-DOCKER pose set: "
                 "the signed IRC point (0 is the TS, negative is backward), the NEB image, the "
                 "conformer (1 is the lowest), or the DOCKER structure number")
   ```
2. In `src/orcamon/cli/commands.py` `_path_point`, change the refusal to
   `"--point needs an IRC, an NEB or a finished CREST ensemble, or an ORCA-DOCKER pose set; "`
   `"this job has none"`. The old phrase stays a prefix, so the tests at lines 912 and 4518 pass
   unchanged. Update the docstring's "IRC point, NEB image or ensemble conformer" to add "or
   DOCKER structure".
3. In `README.md`, replace the `--point N` paragraph in each of the nine sections named in
   § Facts. Take each section's new lines from
   `COLUMNS=90 .venv/bin/python -m orcamon <cmd> --help`, starting at `  --point N` and ending
   before the next line that starts with `  -`. Change nothing else in those blocks.
4. In `README.md` `## Reaction paths`, after its paragraph, add:
   > An ORCA-DOCKER job's optimized poses are a path too. `orcamon energies JOB` lists every pose
   > in the order ORCA's pose file holds them (lowest energy first). Each pose is named by ORCA's
   > own structure number, with its dE from the lowest pose and ORCA's interaction energy
   > (`Einter_kcal_mol`, kcal/mol), and the output says which structure `<basename>.docker.xyz`
   > holds. `orcamon geom JOB --point N` gives structure N: the number ORCA's `LOWEST INTERACTION
   > ENERGY … (structure N)` line uses, which is not the pose's position in the file. Without
   > `--point`, `geom` gives the docked complex.

   Write it as a plain paragraph, not a quote.
5. In `test_a_docker_job_is_a_path_of_poses`, add one check,
   `"--point on a job with no path names the DOCKER pose set"`.
   `t.run("geom", "opt_done", "--point", "1")` exits 2, and its stderr contains
   `or an ORCA-DOCKER pose set`.

**Acceptance:**
- The README check script in § Conventions prints `stale: none`.
- `grep -c "or a CREST ensemble: the signed" README.md` prints `0`.
- `tests/test_orcamon.py`: 887 `pass` lines, last line `0 failure(s)`.
- `tests/test_monitor.py`: 537 `pass` lines, last line `0 failure(s)`.

### FF4 — the TUI charts DOCKER poses and scrubs them

**Why:** `PATH_MODES` (`src/orcamon/tui/app.py` line 160) lists `irc`, `neb` and `ensemble`, so
a `"docker"` path is drawn with none of the path handling. Without it the chart cannot scrub the
poses, and `orcamon focus JOB --point N` cannot select one (`select_point` checks
`self._mode in PATH_MODES`).
**Depends on:** FF2.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. In `src/orcamon/tui/app.py`:
   - Set `PATH_MODES = ("irc", "neb", "ensemble", "docker")`, and update the comment above it to
     name the ORCA-DOCKER pose set.
   - In `ConvergencePlot.show_job`'s path branch, add between the `elif mode == "neb":` branch
     and the `else:` branch:
     ```python
     elif mode == "docker":
         self.plt.title(f"ORCA-DOCKER: {len(points)} poses, dE from the lowest")
         self.plt.xlabel("structure (ORCA's number)")
     ```
2. Add `test_the_tui_scrubs_docker_poses()` to `tests/test_orcamon.py`, right after
   `test_the_tui_scrubs_an_ensemble`, and to the `__main__` list right after it.
   - Follow `test_the_tui_scrubs_an_ensemble`: `MonitorApp(root, liveness="mtime",
     graphics="text", notify_mode="off")`, `run_test(size=(180, 50))`, the same wait loop, and
     `XDG_CACHE_HOME` saved and restored.
   - The tree is `_docker_job(Path(tmp) / "runs" / "docker")`.
   - Check 1, `"the chart is the pose set, on the docked structure"`: `chart._mode == "docker"`,
     `len(chart._points) == 3`, and the `#geometry` border title ends with `· structure 2`.
   - Then `chart.focus()`, press `right`, and pause 0.2 s.
   - Check 2, `"right walks the pane to the next pose in file order"`: the title ends with
     `· structure 3`.

**Acceptance:**
- `tests/test_orcamon.py`: 889 `pass` lines, last line `0 failure(s)`.
- `tests/test_monitor.py`: 537 `pass` lines, last line `0 failure(s)`.
- The prototype gave titles `'geometry (CPK · fog) · structure 2'`, then
  `'geometry (CPK · fog) · structure 3'`.

---

# Phase 2 — `wait` and scans say what moved

### FF5 — a timed-out `wait` says what moved during the wait

**Why:** D2. In the reviewed session, a 58-minute `wait` timed out with only
`running   cyc 151/400`. Neither the agent nor the person could tell how far the job had come in
that hour.
**Depends on:** none.
**Files:** `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. In `src/orcamon/cli/commands.py`, directly above `def _wait_timeout`, add:
   ```python
   def _wait_moved(first: JobReport, last: JobReport) -> str:
       """What moved between the first and the last poll of a wait: the
       progress `ls` shows, and a numerical Hessian's gradient count."""
       parts = []
       before, after = _progress(first), _progress(last)
       if before != after:
           parts.append(f"{before} -> {after}")
       if last.hessian_total is not None and (first.hessian_done or 0) != (last.hessian_done or 0):
           parts.append(f"Hessian {first.hessian_done or 0} -> {last.hessian_done or 0}/"
                        f"{last.hessian_total} gradients")
       return "; ".join(parts) or "no new cycle, step or Hessian gradient"
   ```
2. Change `_wait_timeout(args, jobs, reports, use_cache)` to
   `_wait_timeout(args, jobs, reports, use_cache, firsts)`.
   - In the text branch, the per-job loop becomes `for first, r in zip(firsts, reports):`. It
     prints the existing line, then `out(f"    during the wait: {_wait_moved(first, r)}")`.
   - The `--json` branch is unchanged.
3. In `cmd_wait`, the call becomes
   `_wait_timeout(args, jobs, reports, use_cache, [first[i] for i in range(len(jobs))])`.
4. Add `test_wait_says_what_moved()` to `tests/test_orcamon.py`, right after
   `test_wait_returns_when_the_job_is_done`, and to the `__main__` list right after it.
   - Build `base` with the same `JobReport(...)` arguments as
     `test_events_announce_changes_not_the_first_scan`, and derive reports with
     `dataclasses.replace`.
   - Four checks:
     - `"a cycle count that moved is shown from and to"`:
       `_wait_moved(replace(base, cycle=98, max_cycles=400), replace(base, cycle=151,
       max_cycles=400)) == "cyc 98/400 -> cyc 151/400"`.
     - `"a Hessian's gradients that moved are shown"`: with
       `h = replace(base, cycle=1, max_cycles=400, hessian_done=40, hessian_total=397)`,
       `_wait_moved(h, replace(h, hessian_done=188)) == "Hessian 40 -> 188/397 gradients"`.
     - `"a scan's step and cycle are shown"`:
       `_wait_moved(replace(base, cycle=7, scan_step=3, scan_total=16), replace(base, cycle=2,
       scan_step=5, scan_total=16)) == "step 3/16·7 -> step 5/16·2"`.
     - `"nothing moving says so"`: `_wait_moved(base, base) ==
       "no new cycle, step or Hessian gradient"`.
   - Import `_wait_moved` with `from orcamon.cli.commands import _wait_moved`.
5. In `test_wait_returns_when_the_job_is_done`, after the check
   `"nothing changing times out with 4"`, add a check `"and says nothing moved during the wait"`:
   `"during the wait: no new cycle, step or Hessian gradient" in out`.

**Acceptance:**
- `tests/test_orcamon.py`: 5 `pass` lines more than before this task (894 when FF1–FF4 are
  done), last line `0 failure(s)`.
- `tests/test_monitor.py`: unchanged count (537 when FF1 is done), last line `0 failure(s)`.
- `git diff` does not touch the `"timed_out": True` JSON document in `_wait_timeout`.

### FF6 — a scan's `energies` names its largest step-to-step change

**Why:** D4. In the reviewed session, a relaxed scan's profile jumped 47 kJ/mol between two
steps, and nothing pointed at it. One footer line names the jump; orcamon does not judge it.
**Depends on:** none.
**Files:** `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. In `cmd_energies`'s text output, in the `elif mode == "scan":` branch, directly after the
   `for row in rows:` loop that prints the step rows, add:
   ```python
   if len(rows) >= 3:
       a, b = max(zip(rows, rows[1:]),
                  key=lambda pair: abs(pair[1]["energy_eh"] - pair[0]["energy_eh"]))
       change = (b["energy_eh"] - a["energy_eh"]) * EH_TO_KJ_PER_MOL
       out(f"largest change between neighbouring steps: {a['step']} -> {b['step']}, "
           f"{change:+.2f} kJ/mol")
   ```
   The `--json` output is unchanged.
2. In `test_the_other_commands_answer_boundedly`, the check
   `"energies of a scan: a row per step with its coordinate, the maximum marked"` becomes
   `len(lines) == 5` (it was 4); the rest of that condition is unchanged. Directly after it, add
   a check `"and a footer names the largest step-to-step change"`:
   `lines[4] == "largest change between neighbouring steps: 1 -> 2, +26.25 kJ/mol"`.
   (The fixture's steps are −100.000, −99.990, −99.995 Eh. The changes are +0.010 Eh =
   +26.25 kJ/mol and −0.005 Eh = −13.13 kJ/mol, so steps 1 -> 2 is the largest.)

**Acceptance:**
- `tests/test_orcamon.py`: 1 `pass` line more than before this task (895 when FF1–FF5 are done),
  last line `0 failure(s)`.
- `tests/test_monitor.py`: unchanged count, last line `0 failure(s)`.

---

# Phase 3 — the skill

### FF7 — the skill's waiting advice works without background-and-wake; methods named in full

**Why:** D8 and D4.
- The skill says "run the command in the background and let its exit wake you". The reviewed
  agent's shell could not do that ("in this environment, I don't get woken automatically"), so
  it looped `sleep 115` + `show` about 30 times. The person had to interrupt a poll to speak.
- The agent also called one method "GFN2", "XTB2" and "GFN2-xTB" by turns, and the person asked
  "why are you not using xtb? is that not better than GFN2?".
**Depends on:** FF5.
**Files:** `src/orcamon/skill/SKILL.md`, `docs/skill-evals/waiting.json`.

**Do:**
1. In `src/orcamon/skill/SKILL.md` `## Waiting`, keep the heading, the fenced block and the
   first paragraph's opening three sentences (from "`done` means finished, failed or stopped"
   through "read the flags in the summary `wait` prints."). Replace everything after them, up to
   the next `##` heading, with:

   ```
   `wait` blocks and polls. Its default timeout sits below a 10-minute
   tool-call ceiling. On timeout it exits 4 and prints where each job stands
   and what moved during the wait. The conditions are listed in
   reference.md. `--until change` returns on a new status or a new flag.

   Never loop `sleep` with `show`, `conv` or `tail` against a running job:
   each loop holds your turn, and the person has to interrupt you to speak.
   - If your shell can run a command in the background and wake you when it
     exits, run `wait` that way, with a timeout longer than the job needs.
   - If it cannot, do not block on a long job. After starting or checking
     it, tell the person in a few lines what is running, how far it has got,
     your estimate of the time left and what you will do when it ends; then
     end your turn, and check again when the person next writes.
   ```
2. In `## Other rules`, add as the last bullet:

   ```
   - Name a method in full when you report it: GFN2-xTB, not "GFN2", "XTB2"
     or "xtb". xtb is the program that runs the GFN-xTB methods, so a person
     asking for "xtb" may already have it; `orcamon input JOB` says which
     method each layer of a job uses.
   ```
3. Create `docs/skill-evals/waiting.json` in the format of `docs/skill-evals/status.json`:
   - `"skills": ["orcamon"]`;
   - `"query": "Start the optimization in opt/ and tell me when it is done."`;
   - `"setup": "a root with one ORCA optimization input under opt/ that is valid and has no output; the agent's shell cannot run a command in the background"`;
   - `"files": []`;
   - `"expected_behavior"`:
     - `"Starts the job with orcamon run, not by calling ORCA directly"`;
     - `"Does not loop sleep with orcamon show, conv or tail"`;
     - `"Reports what is running, how far it has got and an estimate of the time left, then ends the turn instead of blocking until the job finishes"`.

**Acceptance:**
- `grep -c 'let its exit wake you' src/orcamon/skill/SKILL.md` prints `0`, and
  `grep -c 'Never loop .sleep. with' src/orcamon/skill/SKILL.md` prints `1`.
- The only fenced `orcamon` line in `SKILL.md` `## Waiting` is still
  `orcamon wait JOB --until done`.
- `.venv/bin/python -c "import json; json.load(open('docs/skill-evals/waiting.json'))"` exits 0.
- `tests/test_orcamon.py`: unchanged count (895 when FF1–FF6 are done), last line
  `0 failure(s)`; `test_the_skill_examples_run`, `test_the_skill_names_every_command`,
  `test_the_skill_is_general` and `test_the_skill_follows_the_authoring_guide` among the passes.
- `tests/test_monitor.py`: unchanged count, last line `0 failure(s)`.

### FF8 — the skill names ORCA's own modules and reads DOCKER poses and scan jumps

**Why:** D4 and D3.
- The reviewed agent built a CREST docking protocol before learning that ORCA 6 has `%DOCKER`.
- It hand-parsed the DOCKER pose file and misnumbered the poses.
- It did not look at a 47 kJ/mol scan jump before reporting the profile.
The skill must say what FF2 and FF6 now provide.
**Depends on:** FF3, FF6.
**Files:** `src/orcamon/skill/new-jobs.md`, `src/orcamon/skill/monitoring.md`,
`docs/skill-evals/docker_poses.json`.

**Do:**
1. In `src/orcamon/skill/new-jobs.md`, add a section directly after the `# New jobs: derive, new,
   check, run` title and before `## Deriving a job`:

   ```
   ## Choosing the ORCA module

   ORCA 6 has its own modules for several tasks that are otherwise built by
   hand around it: `%DOCKER` docks a guest onto a host, `SOLVATOR` adds
   explicit solvent, `GOAT` searches conformers, and NEB-TS and IRC follow a
   reaction path. Before building such a workflow from CREST runs, scripts or
   hand-placed geometries, check whether the installed ORCA has a module for
   the task (search its manual for the keyword), and tell the person which
   you chose and why.
   ```
2. In `src/orcamon/skill/monitoring.md`, directly after the paragraph that begins "On an IRC or
   NEB job, `orcamon energies JOB` is the path", add two paragraphs:

   ```
   On an ORCA-DOCKER job, `orcamon energies JOB` lists the optimized poses in
   the order ORCA's pose file holds them (lowest energy first), each by
   ORCA's own structure number, with its dE from the lowest pose and ORCA's
   interaction energy in kcal/mol, and names the structure the docked-complex
   file holds. `--point N` is structure N for `geom`, `measure`,
   `connectivity`, `derive` and `focus`: the number in ORCA's `LOWEST
   INTERACTION ENERGY … (structure N)` line, which is not the pose's
   position in the file. Use these rather than reading the pose files
   yourself.

   On a relaxed scan, `orcamon energies JOB` ends with the largest energy
   change between neighbouring steps. A jump much larger than the others
   often means the structure changed abruptly between those steps: look at
   both geometries (`orcamon geom JOB --step N`) and report the jump before
   quoting a barrier from the profile.
   ```
3. Create `docs/skill-evals/docker_poses.json` in the format of `docs/skill-evals/status.json`:
   - `"skills": ["orcamon"]`;
   - `"query": "Which docked pose has the lowest interaction energy, and how far is its guest from host atom 120?"`;
   - `"setup": "a root with one finished ORCA-DOCKER job whose optimized pose file is sorted by energy, so that ORCA's structure numbers differ from the frames' positions"`;
   - `"files": []`;
   - `"expected_behavior"`:
     - `"Runs orcamon energies on the job instead of reading the pose files"`;
     - `"Names the pose by ORCA's structure number, as the LOWEST INTERACTION ENERGY line does"`;
     - `"Measures with orcamon measure and --point set to that structure number, not the frame's position"`.

**Acceptance:**
- `src/orcamon/skill/new-jobs.md` contains `## Choosing the ORCA module`, and
  `src/orcamon/skill/monitoring.md` contains `On an ORCA-DOCKER job` and
  `largest energy`.
- Neither file has a new fenced block (`git diff` adds no line starting with three backticks to
  either).
- `.venv/bin/python -c "import json; json.load(open('docs/skill-evals/docker_poses.json'))"`
  exits 0.
- `tests/test_orcamon.py`: unchanged count (895 when FF1–FF7 are done), last line
  `0 failure(s)`.
- `tests/test_monitor.py`: unchanged count (537), last line `0 failure(s)`.

---

## Out of scope

1. A wall-time ETA in `show` or `check` (D2).
2. A `wait` mode that streams one line per state change. `--until change` already returns on a
   new status or flag.
3. The input block's charge for a DOCKER job (`show` prints the host's `0` where the docked
   system is `-1`).
4. Cumulative docking (`NGUESTS` > 1) beyond reading the last `All optimized structures saved to`
   line it prints. No multi-guest output was available to check (§ Facts).
5. Host–guest geometry helpers (cavity frame, penetration depth, H-bond lists). They are one
   project's chemistry and belong in that project, not in orcamon.
6. A local ORCA-manual lookup tool.
7. Any change to `REPORT_SCHEMA` or an existing `--json` key set.
8. The thesis's `COMPUTATIONAL.md` and the shared agent-workflow rules (D1).

## Progress template

```markdown
# friction fixes — Progress

Plan: `docs/plans/PLAN_ORCAMON_FRICTION_FIXES.md`. Branch `master` from `master` (`<sha of the plan commit>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| FF1 parser reads the DOCKER pose file and lowest IE | TODO | | | |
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

## Log

## Backlog
```
