# orcamon — scanning, provenance and measurement friction (AF1–AF10)

**Written:** 2026-10-08, revised the same day after a plan review. **Verified against:** `master`
at `ae3b8ef` (both suites run there: 539/922; every task's code prototyped in a scratch copy of
that tree and its test values measured, see § Facts).
**Branch:** `master` (this repo commits straight to `master`).
**Progress file:** `docs/plans/PLAN_ORCAMON_AGENT_FRICTION_PROGRESS.md` (template at the end).

A review of an agent session (`~/masterThesis/session-orcamon.md`) found the agent spent most of
its time and tokens on work orcamon should do for it: it hand-wrote the `%geom Scan` block and knew
only from a stale comment to delete `Calc_Hess`; it reverse-engineered which atoms a selection
named by reading eight `job.inp` files and a dozen `measure` calls; it looped one `measure`
process per atom pair; and `check` told it a frequency job would compute two Hessians when ORCA
computes one. This plan makes scanning a first-class `derive` operation, fixes that Hessian
estimate, surfaces an input's own leading comments and its current bond list, and trims the
remaining read round-trips.

**The goal a deviation must still meet:**
- `orcamon derive --scan-distance/--scan-angle/--scan-dihedral` writes a checked relaxed-scan
  job, removes `Calc_Hess`/`Recalc_Hess` and says so, refuses a `!` line with no optimization, and
  never needs a hand-edited `%geom`;
- `check` counts a seed Hessian only when the job optimizes, and warns (`scan_hessian`) when a
  scan keeps `Calc_Hess`/`Recalc_Hess`;
- `orcamon notes` and `orcamon connectivity --list` answer what the reviewed agent dug out of raw
  files;
- no existing `--json` key is removed, `REPORT_SCHEMA` is unchanged, and both suites end
  `0 failure(s)`.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

Create the scratch directories first: `mkdir -p /tmp/orcamon_af/xdg /tmp/orcamon_af/state
/tmp/orcamon_af/config`.

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer, core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` | 539 `pass` lines, last line `0 failure(s)` | ~2 s |
| CLI, TUI, skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_af/xdg XDG_STATE_HOME=/tmp/orcamon_af/state XDG_CONFIG_HOME=/tmp/orcamon_af/config .venv/bin/python tests/test_orcamon.py` | 922 `pass` lines, last line `0 failure(s)` | ~3 min; give the bash call a timeout of at least 420000 ms |
| README `--help` blocks | `/home/madsr2d2/dev/orcamon` | the README check in § Conventions, with the commands the task names | `README help blocks: all match` | ~5 s |

Count `pass` lines by piping a command's output into `grep -c '^  pass'`. Every task runs both
suites. Each task's **Acceptance** gives its count as the run's baseline plus the checks it adds.
Every test builds a synthetic tree under `tempfile.TemporaryDirectory()` (or `_Tree()`), reads no
real job, and starts no program. A new test function runs only if it is added to the explicit list
in `if __name__ == "__main__":` at the bottom of its file.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- the measured suite baseline differs from the table for a reason other than an earlier task of
  this plan (report the measured counts);
- a change would remove or rename an existing `--json` key, or touch `REPORT_SCHEMA`;
- an existing assertion outside the ones a task's **Do** names would have to change;
- a fact in § Facts does not hold on the checkout (for example `with_inhess` is not as quoted,
  or `_SCAN_RE` is not the scan detector);
- a test value the plan gives (an exact string, a count, a distance) does not come out, after the
  code is written as the task says: report the value you got; never copy it into the test.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never read, write or run anything in a real job directory from a test or a task; tests build
  synthetic trees only.
- Never start, stop or signal ORCA, xtb or CREST.
- Never remove or rename an existing `--json` key; never change `REPORT_SCHEMA`
  (`test_report_keys_are_stable`).
- Never define the same top-level name in both `tests/test_monitor.py` and
  `tests/test_orcamon.py`; a fixture both need lives in `test_monitor.py` and
  `test_orcamon.py` imports it.
- Never add a new root `test_*.py` file.
- Never put an `orcamon …` line in a fenced code block under `src/orcamon/skill/`
  (`test_the_skill_examples_run` executes them); keep the fenced blocks already there.
- Never add a new `src/orcamon/skill/*.md` file: `test_the_skill_follows_the_authoring_guide`
  pins the six hand-written files. Edit the existing six.
- Never put this project's atom numbers, job names or chemistry into `src/orcamon/` or the
  README (CLAUDE.md): examples use small generic numbers such as `0:12` or `0,1`.
- Never edit anything outside `/home/madsr2d2/dev/orcamon`.
- Never push.

## Scope

**In scope:** `orcamon derive --scan-distance/--scan-angle/--scan-dihedral/--scan-from`; the
`check` seed-Hessian estimate and its `scan_hessian` warning; a new `orcamon notes` command;
`orcamon connectivity --list`; `orcamon geom --atoms`; `orcamon measure --group`; the tests for
each; `src/orcamon/skill/*.md`, `docs/skill-evals/*.json`, and the README.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | A scan is built by `derive`, never by hand: `--scan-distance I J END N`, `--scan-angle A B C END N` and `--scan-dihedral A B C D END N`, with `--scan-from VALUE` to set the start (default: the coordinate's value in the chosen geometry, measured). N is ORCA's third number: the count of points, both ends included (orcamon's "step 1/16"), so N ≥ 2. This is what the reviewed person asked for: "start at the distance in the seed geom … use the freq geom as the seed directly". | user, 2026-10-08 |
| D2 | `derive` with a scan replaces any existing Scan block (an own-line `Scan … end`, or a `%geom Scan … end` opener), removes `Calc_Hess` and `Recalc_Hess` (a relaxed scan is driven by the model Hessian, as the person's own scan inputs record), and names the removed lines in its text and in the JSON `scan.removed`. It refuses `--scan-*` with `--crest` or `--inhess`, and refuses when the written `!` line runs no optimizer (`OPTIMIZER_RUN_TYPES`): ORCA reads `%geom Scan` only in an optimization, and a scan derived from a frequency job without `--keywords` would otherwise keep `Freq` and not scan. | user (accepted the review's recommendation), 2026-10-08 |
| D3 | The input's leading `#` comment block is a new command, `orcamon notes JOB` (text and JSON), not a flag on `input`: it keeps `input`'s JSON key set unchanged. | user, 2026-10-08 |
| D4 | `connectivity --list` adds the current bonds in text, and adds a `current` key to its JSON only when `--list` is given, so the no-flag document is unchanged. The list uses `edit.bonded_pairs`, the same rule as the `bonds` count, so its length always equals `bonds`. | planner, 2026-10-08 |
| D5 | `geom --atoms SPEC` selects by ORCA's 0-based numbers on the whole geometry; with `--region qm` it keeps those of them in the QM region, and refuses when none is. The text stays a valid XYZ whose comment line ends ` · atoms <ranges>`; the JSON adds `indices` (the ORCA numbers of the rows) only when `--atoms` is given; `region` keeps its values `all`/`qm`. | planner, 2026-10-08 |
| D6 | `measure --group SPEC` (repeatable, comma-separated atoms) takes several measurements at once; the positional atom list stays for one. One measurement (positional, or a single `--group`) keeps the current text and JSON shape exactly; several give one text line each and a JSON `measurements` list. | planner, 2026-10-08 |
| D7 | `check` counts a seed Hessian (`seed_hessian_displacements`) only when the input's run types include an optimizer (`OPTIMIZER_RUN_TYPES`): measured on ORCA 6.1.1, a frequency-only job with `Calc_Hess true` computes one Hessian (§ Facts). There is no `freq_calc_hess` warning. A new warning `scan_hessian` names a scan that keeps `Calc_Hess`/`Recalc_Hess`; it is a warning, not an error. | user (accepted the review's recommendation), 2026-10-08 |
| D8 | The base branch is `master`, as the repo requires; the plan and its work commit there. The tree must be clean before hand-off. | user + planner, 2026-10-08 |

## Facts (verified 2026-10-08, base `ae3b8ef`)

Line numbers are as of `ae3b8ef` and are given beside the function or quoted line; they move once
a task edits the file.

**Environment.** `/home/madsr2d2/dev/orcamon/.venv/bin/python` is Python 3.12.3; orcamon is
installed editable in that venv. The package is `src/orcamon/`. No network is needed or allowed.

**Suite baseline, measured at `ae3b8ef`:** `tests/test_monitor.py` → 539 `pass`,
`0 failure(s)`, ~2 s. `tests/test_orcamon.py` → 922 `pass`, `0 failure(s)`, ~3 min.

**Prototype, measured.** Every code block in AF1–AF3 and AF5–AF8 (plus AF5's `SKILL.md`
sentence) was applied to a scratch copy of `ae3b8ef` (`git archive HEAD`, run with `PYTHONPATH`
pointing at the copy's `src`). Every expected string, count and distance in those tasks'
assertions came out of that copy, and with all of that code in place the existing suites still
end 539 / 922 `pass`, `0 failure(s)`: no existing assertion changes. Two traps were found that
way and are written into AF2: the `--crest` refusal's message is pinned, and `_derive_command_job`
has a JSON block of the same shape as `cmd_derive`'s. Arithmetic values are also hand-checked
(distances, `3 × atoms`, `6 × atoms`).

**ORCA and `Calc_Hess` in a frequency job, measured** (read-only, the person's finished jobs, ORCA
`Program Version 6.1.1`): three `! QM/XTB B97-3c ddCOSMO(Water) Freq TightSCF` inputs with
`%geom … Calc_Hess true … end` (`numfreq_ts_dioxirane_full_b973c-xtb`, `freq_step4_…`,
`freq_step8_…` under `~/masterThesis/computational/acd_hoo_dock/`, 133 atoms) each print one
`ORCA NUMERICAL FREQUENCIES` section with `Number of displacements ... 798 - 6` and count to
`(of 792)`, and no seed Hessian before it. 792 = 6 × 133 − 6: one central-difference Hessian.
`check` at `ae3b8ef` nevertheless reports "seed about 399" for such an input (inputcheck.py
line 140 counts the seed for any `Calc_Hess true` on a multilayer or `NumHess` input).

**Scan inputs in the wild, measured** (read-only grep of the person's tree): all 20 ORCA inputs
with a scan write `%geom` on its own line and `Scan` on the next, e.g.
`%geom\n  Scan\n    B 116 131 = 3.05, 1.45, 16\n  end\n  MaxIter 200\nend`; none uses the
`%geom Scan` opener of ORCA's manual, which `with_scan` handles anyway (D2). A finished 16-point
scan's profile has 16 rows, step 1 at the first value and step 16 at the last: N counts points.
No check against a running ORCA is made by this plan (it must not start ORCA); the written block is
character-for-character the form those 20 inputs used.

**Draft engine (`src/orcamon/core/draft.py`), read:**
- `import re` (line 27); `from .orca_input import _COORDS_RE, _QMATOMS_RE, initial_hessian`
  (line 35); `_GEOM_LINE_RE = re.compile(r"^[ \t]*%geom\b.*$", re.IGNORECASE | re.MULTILINE)`
  (line 46); `class DraftError(ValueError)` (line 53); `xyz_text(atoms, comment)` (line 75).
- `with_inhess(text, hess)` (line 114) is the template for a text transform; `with_qm_atoms`
  follows it (line 139).
- `write_draft(job, atoms, directory, note, keywords=None, inhess=None, qm_atoms=None,
  whole_system=True, charge=None, keep_header=True) -> Draft` (line 234) and
  `write_replace(job, atoms, note, keywords=None, inhess=None, qm_atoms=None) -> Replace`
  (line 354). Each has exactly one block
  `    if qm_atoms is not None:\n        written_text = with_qm_atoms(written_text, qm_atoms)\n    m = _COORDS_RE.search(written_text)`.

**Input reading (`src/orcamon/core/orca_input.py`), read:**
- `RUN_TYPE_KEYWORDS` (line 18) lists the run-type words, including `TIGHTOPT`, `COPT`, `SCANTS`;
  `MULTIPLICITY_NAMES = {` follows it (line 31).
- `_COMMENT_RE = re.compile(r"#.*$", re.M)` (line 36); `parse_input(text)` (line 138) strips
  comments, collects the `!` words into `keywords` and the run-type ones into `run_types` (as
  written, e.g. `"TightOpt"`), and appends `"Scan"` when `_SCAN_RE` (line 53) matches.
- `parse_input("! B97-3c Opt").run_types == ["Opt"]` (measured in the prototype).

**`derive` (`src/orcamon/cli/commands.py`), read:**
- Line 32: `from ..core.orca_input import qm_atoms`. Line 27–29: `measure`,
  `measurement_text`, `bonds` are imported from `..core.geometry`; `draft`, `edit`, `selection`
  from `..core` (line 25); `math` (line 13) and `re` (line 15) are imported.
- `_derive_command_job(args, job)` (line 1338) refuses a list of options with `--crest` in one
  `if` ending `or args.like is not None:` (line 1346–1349). Its message is pinned by two tests:
  `"--inhess, --like and the QM options are for ORCA inputs"` (test_orcamon.py line 6913) and
  `"are for ORCA inputs"` (line 11048). Measured: adding the scan flags to that message fails
  the first, so the scan flags get their own refusal (AF2).
- `cmd_derive(args, job)` (line 1494, decorated `@_with_job`): resolves `--inhess` into `inhess`
  (line 1543–1553), `point = _requested_point(args, job)` (line 1554), the `--like` block ends
  `_same_system(template, job, point.atoms)` (line 1565). The replace path calls
  `draft.write_replace(job, point.atoms, note, keywords=args.keywords, inhess=inhess,
  qm_atoms=after)` (line 1602); the draft path calls `draft.write_draft(template, point.atoms,
  Path(args.draft), note, keywords=args.keywords, inhess=inhess, qm_atoms=after,
  keep_header=template is job)` (line 1647). Both JSON documents start
  `"job": job.label, "point": _point_doc(point),`; both text branches have `text += qm_lines`
  followed by `text += [f"warning: {w}" for w in written.warnings]`.
- `_requested_point` falls back to the input's own geometry for a job with no output (measured:
  `derive` on an input-only job reports `· input geometry`).
- No test pins `derive`'s JSON key set (`set(doc)` appears only for `new` and `ls --levels`).

**`check` (`src/orcamon/core/inputcheck.py`), read:** imports `re` (line 20) and
`from .orca_input import _COMMENT_RE, atom_references, initial_hessian, qm_atoms` (line 27).
`check_input(job)` (line 60) sets `hess = initial_hessian(text)` (line 91); inside `if atoms:` it
has `if hess == {"kind": "Calc_Hess", "value": True} and (inp.multilayer or numhess):` /
`seed_hessian_displacements = 3 * n` (lines 140–141), then `runs = {r.lower() for r in
inp.run_types}` (line 142). `cpus = os.cpu_count()` is at line 206. `_check_lines` (commands.py
line 1878) prints `warning: <message>` per warning and `· numerical Hessian seed about S, final
about F displaced gradients`. The three existing tests of the seed count
(`test_check_names_a_missing_hessian_and_the_freq_cost`, test_orcamon.py line 7064) all use
`OptTS`, so D7 does not change them (measured: the suite passes with D7's code).

**`notes` target, read:** `cmd_input` (commands.py line 2749, `@_with_job`) ends `out.flush()` /
`return _job_exit(job)` before `@_with_job` / `def cmd_errors`. `Out`, `_emit_json`,
`_orca_only`, `_job_exit`, `UsageError` are module-level in commands.py. The CLI's `input` block
is cli/__init__.py lines 472–474.

**`connectivity`, read:** `cmd_connectivity` (commands.py line 1936). `formed, broken, n =
edit.bond_changes(before_atoms, after_atoms)` (line 1960), and `n` is
`len(edit.bonded_pairs(after_atoms))` (edit.py line 670): `bonds()` plus close H–H pairs. The JSON
branch is one literal `_emit_json({...})` (line 1994); the text branch's last appended line is
`lines.append("bonds: under 1.2 × the sum of the two covalent radii (Cordero 2008), "` (line
2031), and `test_connectivity_names_bonds_made_and_broken` asserts it is the last line.

**`geom`, read:** `cmd_geom` (commands.py line 711): `atoms = point.atoms` / `region = "all"` /
the `--region qm` filter on `state.qm_atom_indices` (lines 715–719); JSON `{"job", "region",
"point", "atoms"}` (line 726); text first line `str(len(atoms))`, second the comment (line 732).
`selection.parse_ranges(spec, n)` raises `ValueError` (`SelectionError` is a `ValueError`) with
`atom 5 is out of range: the geometry has 3 atoms (0-2)` for an atom past the end.
`selection.format_ranges(atoms, sep)` writes `0:2,5`-style ranges. `_multilayer_job`
(test_monitor.py line 3130) is an 8-atom job `multi` with `QMAtoms {5:7}`; `geom multi --region
qm` gives 3 atoms (test_orcamon.py line 836).

**`measure`, read:** `cmd_measure` (commands.py line 785) through the line before
`# --- select ---`; the parser's positional is `p.add_argument("atoms", nargs="+", type=int,
metavar="ATOM",` (cli/__init__.py line 159). `test_measure_names_the_geometry_it_measured`
(test_orcamon.py line 1136) pins `distance 0-1: 0.960 Å (O-H) · water · cycle 2`, the JSON shape
`{"job", "point", "atoms", "kind", "value", "unit"}`, and `measure water 0` → exit 2,
`measure takes 2 to 4 atoms, got 1`.

**Test fixtures, read:** `_orcamon(argv) -> (code, stdout, stderr)` (test_orcamon.py line 414);
`_json(argv) -> (code, doc_or_None, stderr)` (line 425) appends `--json`. `_water_job(root)`
(line 195) writes `water/job.inp` = `"! B97-3c Opt Freq PAL4\n%maxcore 2000\n* xyz 0 1\nO 0 0 0\n*\n"`
and an output whose latest geometry (cycle 2) has distance 0-1 = 0.960 Å and angle
1-0-2 = 104.4702941°. `_CYCLE` and `_DONE` are module-level in test_orcamon.py. In
test_monitor.py `Job`, `Liveness` and `Path` are module-level imports
(`test_a_draft_is_a_new_job_beside_the_old`, line 4158, uses them).

**Skill tests, read:** `test_the_skill_names_every_command` (test_orcamon.py line 8960): every
registered command appears as `` `orcamon NAME`` in the hand-written body, and every such mention
is a registered command. `test_the_skill_reference_matches_the_parser` (line 9015) checks the
reference generated at install time (`reference.md` is not a committed file). `test_the_skill_
follows_the_authoring_guide` (line 9097): `SKILL.md` ≤ 300 lines, every file ≤ 500, every file
over 100 lines has `## Contents` in its first 20 lines, exactly six files. Sizes now: `SKILL.md`
227, `editing.md` 119 (has Contents), `new-jobs.md` 100 (no Contents), `crest.md` 95,
`monitoring.md` 86 (no Contents), `building.md` 19. `measure` and `geom` are described in
`monitoring.md` (`## Looking closer`, the paragraph starting "`orcamon measure JOB I J [K [L]]`").

**README, read:** each command has a `### `orcamon CMD`` section whose fenced block is the pasted
`COLUMNS=90 .venv/bin/python -m orcamon CMD --help`; `## Command reference` (line 910) opens
with the pasted top-level `orcamon --help`, which lists every command. Measured at `ae3b8ef`: the
README check in § Conventions prints `README help blocks: all match` for `TOP derive geom measure
connectivity input`, and `['notes']` for `notes`. Section headings: `## Working beside an agent` (347), `## Saving a picture`
(374), `## A new job from an existing one` (457), `## Changing a geometry` (498),
`## Selecting groups of atoms` (578); `### `orcamon input`` (1847), `### `orcamon errors``
(1874). The connectivity prose paragraph starts "`orcamon connectivity JOB` lists the bonds a run
formed and broke" (545).

**`docs/skill-evals/`, read:** one JSON per scenario; `derive.json` is `{"skills": ["orcamon"],
"query": ..., "setup": ..., "files": [], "expected_behavior": [...]}`; no runner exists.

## Conventions

- Standard library only in `core/` and `cli/` at module level; the TUI's dependencies stay in
  `tui/`.
- New tests go in the existing suites, use `check("phrase", condition, detail)` for every
  assertion, build their trees under `tempfile.TemporaryDirectory()` (or `_Tree()`), and are
  added to that file's `__main__` list right after the test named in the task.
- Expected values in tests are the ones written in this plan, never values copied from a run.
  Atom numbers are ORCA's 0-based numbers.
- A transform on input text is a pure `text -> text` function in `draft.py` that raises
  `DraftError` on anything it cannot do, with a `with_` name, as `with_inhess` does.
- A block shown in a ```` ``` ```` fence under a skill or README step is the text to paste, as
  plain prose, **without** the fence lines.
- README `--help` blocks are regenerated with `COLUMNS=90 .venv/bin/python -m orcamon CMD --help`
  (the top-level block with `COLUMNS=90 .venv/bin/python -m orcamon --help`) and pasted verbatim
  over the old block. **The README check** (run from the repo root; `TOP` is the top-level help):
  ```bash
  .venv/bin/python -c "import os,subprocess,sys; r=open('README.md').read(); h=lambda c: subprocess.run(['.venv/bin/python','-m','orcamon',*([] if c=='TOP' else [c]),'--help'],capture_output=True,text=True,env={**os.environ,'COLUMNS':'90'}).stdout.strip(); bad=[c for c in sys.argv[1:] if (lambda o: not o.startswith('usage: orcamon '+('[' if c=='TOP' else c+' ')) or o not in r)(h(c))]; print('README help blocks:', 'all match' if not bad else bad)" TOP derive
  ```
  (list the commands the task changed after the closing quote). It also fails a command whose
  help is not its own: before AF5, `orcamon notes --help` falls through to the TUI's help, and
  the check prints `['notes']` (measured).
- Line numbers are as of `ae3b8ef` and are given beside a name or a quoted line.

---

# Phase 1 — scanning a coordinate

### AF1 — `with_scan` writes a `%geom` Scan block and drops the optimisation Hessian lines

**Why:** the reviewed agent hand-wrote `%geom Scan` and knew only from a stale comment in an old
`job.inp` that `Calc_Hess`/`Recalc_Hess` must go. The text transform belongs beside `with_inhess`
(draft.py line 114) so `derive` can call it and a test can exercise it directly. The optimizer
run-type set is shared by AF2 and AF3, so it is made here.
**Depends on:** none.
**Files:** `src/orcamon/core/orca_input.py`, `src/orcamon/core/draft.py`, `tests/test_monitor.py`.

**Do:**
1. In `src/orcamon/core/orca_input.py`, directly before `MULTIPLICITY_NAMES = {` (line 31), add:
   ```python
   # The run types that drive ORCA's geometry optimizer: the ones a `%geom` block
   # (a Scan, Calc_Hess, Recalc_Hess) acts on. A frequency, a single point or a
   # gradient alone never reads `%geom`.
   OPTIMIZER_RUN_TYPES = frozenset({
       "opt", "copt", "zopt", "gdiis-opt", "looseopt", "normalopt", "tightopt",
       "verytightopt", "optts", "scants",
   })

   ```
2. In `src/orcamon/core/draft.py`, directly after the `_GEOM_LINE_RE = …` line (line 46), add:
   ```python
   # A `%geom` Scan block: the `Scan` line through its `end`; the `%geom Scan`
   # opener ORCA's manual writes, through its `end`; and the two
   # optimisation-only Hessian lines a relaxed scan must not keep.
   _SCAN_BLOCK_RE = re.compile(r"^[ \t]*Scan\b.*?^[ \t]*end\b[^\n]*\n",
                               re.IGNORECASE | re.MULTILINE | re.DOTALL)
   _GEOM_SCAN_OPENER_RE = re.compile(r"^([ \t]*%geom)[ \t]+Scan\b[^\n]*\n.*?^[ \t]*end\b[^\n]*\n",
                                     re.IGNORECASE | re.MULTILINE | re.DOTALL)
   _OPT_HESS_RE = re.compile(r"^[ \t]*(?:Calc_Hess|Recalc_Hess)\b[^\n]*\n?",
                             re.IGNORECASE | re.MULTILINE)
   ```
3. In `draft.py`, directly before `def with_qm_atoms(` (line 139), add:
   ```python
   def _scan_number(value: float) -> str:
       """A scan value as ORCA's inputs write it: at most four decimals, no
       trailing zeros (`3.047`, `1.45`, `62`)."""
       return f"{value:.4f}".rstrip("0").rstrip(".")


   def opt_hessian_lines(text: str) -> list[str]:
       """The `Calc_Hess`/`Recalc_Hess` lines `with_scan` removes, stripped, in
       file order -- what `derive` says it removed (D2)."""
       return [m.group(0).strip() for m in _OPT_HESS_RE.finditer(text)]


   def with_scan(text: str, letter: str, atoms: list[int],
                 start: float, end: float, steps: int) -> str:
       """`text` with a `%geom` Scan block (D2): any existing Scan block is
       replaced -- an own-line `Scan ... end` or a `%geom Scan ... end` opener --
       `Calc_Hess` and `Recalc_Hess` go (a relaxed scan is driven by the model
       Hessian), and the block is written inside the input's `%geom`, made just
       before the `*` geometry line when there is none. A one-line
       `%geom ... end` is refused rather than guessed at."""
       text = _GEOM_SCAN_OPENER_RE.sub(lambda m: m.group(1) + "\n", text)
       text = _SCAN_BLOCK_RE.sub("", text)
       text = _OPT_HESS_RE.sub("", text)
       block = (f"  Scan\n"
                f"    {letter} {' '.join(str(i) for i in atoms)}"
                f" = {_scan_number(start)}, {_scan_number(end)}, {steps}\n"
                f"  end\n")
       m = _GEOM_LINE_RE.search(text)
       if m is not None:
           if re.search(r"\bend\b", m.group(0), re.IGNORECASE):
               raise DraftError("the input's %geom block is on one line: "
                                "derive cannot place a Scan in it")
           line_end = text.find("\n", m.end())
           if line_end < 0:
               return f"{text}\n{block}"
           return text[:line_end + 1] + block + text[line_end + 1:]
       m = _COORDS_RE.search(text)
       if m is None:
           return text
       line_start = text.rfind("\n", 0, m.start()) + 1
       return f"{text[:line_start]}%geom\n{block}end\n{text[line_start:]}"


   ```
4. Give `write_draft` (line 234) a last keyword parameter `scan=None` (after `keep_header`), and
   `write_replace` (line 354) a last keyword parameter `scan=None` (after `qm_atoms`). In each,
   directly after the two lines `if qm_atoms is not None:` /
   `written_text = with_qm_atoms(written_text, qm_atoms)`, add
   `if scan is not None:` / `written_text = with_scan(written_text, *scan)`. Add to each
   docstring: "`scan` (D2), a `(letter, atoms, start, end, n)` tuple, writes a `%geom` Scan block
   and removes `Calc_Hess`/`Recalc_Hess`; None leaves `%geom` alone."
5. In `tests/test_monitor.py`, add `test_with_scan_writes_the_block` right after
   `test_a_draft_can_drop_its_header` (line 4469), and its call right after that test's call in
   the `__main__` list. Import `DraftError`, `_scan_number`, `opt_hessian_lines` and `with_scan`
   from `orcamon.core.draft` and `OPTIMIZER_RUN_TYPES` from `orcamon.core.orca_input` inside the
   test. TWELVE `check(...)` assertions:
   - (1) `with_scan("! B97-3c Opt\n%geom\n  MaxIter 400\n  Calc_Hess true\nend\n* xyzfile 0 1 job.xyz\n", "B", [0, 1], 0.96, 2.0, 5)`
     equals `"! B97-3c Opt\n%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\n  MaxIter 400\nend\n* xyzfile 0 1 job.xyz\n"`;
   - (2) that result contains no `Calc_Hess`;
   - (3) `with_scan("# x\n%geom\n  Recalc_Hess 50\nend\n* xyz 0 1\n*\n", "A", [0, 1, 2], 104.4703, 62.0, 13)`
     contains no `Recalc_Hess` and contains `    A 0 1 2 = 104.4703, 62, 13`;
   - (4) `with_scan("! x\n%geom\n  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\nend\n* xyz 0 1\n*\n", "B", [0, 1], 0.96, 2, 5)`
     equals `"! x\n%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\nend\n* xyz 0 1\n*\n"` (replaced, not duplicated);
   - (5) `with_scan("! Opt\n%geom Scan\n  B 0 1 = 1.0, 2.0, 3\n  end\nend\n* xyz 0 1\n*\n", "B", [0, 1], 0.96, 2, 5)`
     equals `"! Opt\n%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\nend\n* xyz 0 1\n*\n"` (the manual's opener);
   - (6) `with_scan("! x\n* xyzfile 0 1 job.xyz\n", "B", [0, 1], 0.96, 2, 5)` equals
     `"! x\n%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\nend\n* xyzfile 0 1 job.xyz\n"`;
   - (7) `with_scan("! x\n%geom MaxIter 10 end\n* xyz 0 1\n*\n", "B", [0, 1], 1, 2, 3)` raises `DraftError`;
   - (8) `_scan_number(3.0473) == "3.0473"`; (9) `_scan_number(1.45) == "1.45"`;
     (10) `_scan_number(62.0) == "62"`;
   - (11) `opt_hessian_lines("%geom\n  Calc_Hess true\n  Recalc_Hess 50\n# Calc_Hess false\nend\n") == ["Calc_Hess true", "Recalc_Hess 50"]`;
   - (12) `"tightopt" in OPTIMIZER_RUN_TYPES and "scants" in OPTIMIZER_RUN_TYPES and "freq" not in OPTIMIZER_RUN_TYPES`.
6. In the same file, add `test_a_draft_carries_a_scan` right after `test_with_scan_writes_the_block`,
   and its call right after. Under `tempfile.TemporaryDirectory()` as `root`: make `root / "src"`
   with `job.inp` = `"! B97-3c Opt\n%geom\n  MaxIter 400\n  Calc_Hess true\nend\n* xyzfile 0 1 job.xyz\n"`
   and `job.xyz` = `xyz_text(A, "seed")` with
   `A = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0), ("O", 1.2, 0.0, 0.0)]`.
   `job = Job(root / "src", "job", root)`, `job.refresh(Liveness(None, "mtime"))`, then
   `d = write_draft(job, A, root / "scan", "n", keywords="! B97-3c Opt", scan=("B", [0, 1], 0.96, 2.0, 5))`.
   THREE `check(...)` assertions: (1) `d.input.read_text()` equals
   `"# orcamon draft: n\n! B97-3c Opt\n%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\n  MaxIter 400\nend\n* xyzfile 0 1 job.xyz\n"`;
   (2) `d.geometry.read_text()` starts with `"4\n"`; (3) `d.directory == root / "scan"`.

**If unsure:** `re`, `_COORDS_RE`, `_GEOM_LINE_RE` and `DraftError` are all in scope in
`draft.py` (§ Facts); add no import there. Copy the regexes exactly: `_GEOM_SCAN_OPENER_RE` must run
before `_SCAN_BLOCK_RE`, or check (5) fails.

**Acceptance:**
- `tests/test_monitor.py`: ends `0 failure(s)`; the count is the baseline + **15** (12 + 3).
- `tests/test_orcamon.py`: ends `0 failure(s)`, count unchanged by this task.
- `git diff` touches only the three files named in **Files**.

---

### AF2 — `orcamon derive` writes a scan from `--scan-distance`/`--scan-angle`/`--scan-dihedral`

**Why:** D1 and D2. The person's request was "scan the coordinate of the two selected atoms, start
at the distance in the seed geom": `derive --scan-distance I J END N`, with the start measured from
the geometry, instead of a hand-edited `%geom`. The source is often a frequency job, so a scan
whose `!` line has no optimization is refused rather than written.
**Depends on:** AF1.
**Files:** `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `README.md`,
`tests/test_orcamon.py`.

**Do:**
1. In `src/orcamon/cli/commands.py`, change line 32 to
   `from ..core.orca_input import OPTIMIZER_RUN_TYPES, parse_input, qm_atoms`.
2. Directly above `@_with_job` / `def cmd_derive(` (line 1493–1494), add:
   ```python
   # The three scan flags `derive` writes: (dest, ORCA's letter, atoms it takes).
   SCAN_KINDS = (("scan_distance", "B", 2), ("scan_angle", "A", 3), ("scan_dihedral", "D", 4))


   def _scan_spec(args, point):
       """The scan `derive` writes (D1) as {"kind", "letter", "atoms", "start",
       "end", "steps"}, or None. The start is --scan-from, else the coordinate's
       value in the chosen geometry (measured). Every refusal is before anything
       is written."""
       found = next((k for k in SCAN_KINDS if getattr(args, k[0]) is not None), None)
       if found is None:
           if args.scan_from is not None:
               raise UsageError("--scan-from works with --scan-distance, --scan-angle or "
                                "--scan-dihedral")
           return None
       dest, letter, natoms = found
       flag = "--" + dest.replace("_", "-")
       values = list(getattr(args, dest))
       try:
           atoms = [int(v) for v in values[:natoms]]
           end, steps = float(values[natoms]), int(values[natoms + 1])
       except ValueError:
           raise UsageError(f"{flag}: the atoms and N are whole numbers, END a number") from None
       n = len(point.atoms)
       for a in atoms:
           if not 0 <= a < n:
               raise UsageError(f"atom {a} is out of range: the geometry has {n} atoms (0-{n - 1})")
       if len(set(atoms)) != len(atoms):
           raise UsageError(f"{flag}: an atom is named twice")
       if steps < 2:
           raise UsageError("a scan needs N of at least 2: N counts the points, both ends included")
       start = float(args.scan_from) if args.scan_from is not None else measure(point.atoms, atoms)[1]
       kind = {2: "distance", 3: "angle", 4: "dihedral"}[natoms]
       return {"kind": kind, "letter": letter, "atoms": atoms, "start": start,
               "end": end, "steps": steps}


   def _scan_needs_an_optimizer(args, template) -> None:
       """Refuse a scan whose written `!` line runs no optimizer (D2): ORCA reads
       `%geom Scan` only in an optimization, so a scan derived from a frequency
       job without --keywords would not scan."""
       if args.keywords is not None:
           line = args.keywords.strip()
           run_types = parse_input(line if line.startswith("!") else f"! {line}").run_types
       else:
           run_types = template.input.run_types if template.input is not None else []
       if not {r.lower() for r in run_types} & OPTIMIZER_RUN_TYPES:
           raise UsageError("a relaxed scan needs an optimization on the ! line (Opt, TightOpt, "
                            "OptTS, ...): pass --keywords with one")
   ```
3. In `_derive_command_job` (line 1338), leave the existing refusal (lines 1346–1349) and its
   message exactly as they are (two tests pin its wording, § Facts), and directly after it add a
   second refusal:
   ```python
   if args.scan_distance is not None or args.scan_angle is not None \
           or args.scan_dihedral is not None or args.scan_from is not None:
       raise UsageError("--crest writes a new CREST job: --scan-distance, --scan-angle, "
                        "--scan-dihedral and --scan-from are for ORCA inputs")
   ```
4. In `cmd_derive`, directly after the `--like` block (after the line
   `_same_system(template, job, point.atoms)`, line 1565, at the indentation of
   `after = None`), add:
   ```python
   scan = _scan_spec(args, point)
   removed: list[str] = []
   if scan is not None:
       if inhess is not None:
           raise UsageError("--inhess and a --scan-* do not combine: a relaxed scan is "
                            "driven by the model Hessian")
       _scan_needs_an_optimizer(args, template)
       removed = draft.opt_hessian_lines(template.inp_path.read_text(errors="replace"))
       scan["removed"] = removed
   scan_tuple = None if scan is None else (scan["letter"], scan["atoms"], scan["start"],
                                           scan["end"], scan["steps"])
   scan_lines = [] if scan is None else [
       f"scan       {scan['kind']} {scan['atoms']} = {scan['start']:.4f} -> {scan['end']:g}, "
       f"{scan['steps']} steps"]
   if removed:
       scan_lines.append(f"removed    {', '.join(removed)}: a relaxed scan is driven by "
                         "the model Hessian")
   ```
5. Still in `cmd_derive` (not in `_derive_command_job`): add `scan=scan_tuple` as the last
   argument of the `draft.write_replace(...)` call (line 1602) and of the `draft.write_draft(...)`
   call (line 1647); in the two `_emit_json({...})` documents of `cmd_derive` (the `"replace": {`
   one, line ~1609, and the `"draft": {` one, line ~1659) add `"scan": scan,` directly after
   `"point": _point_doc(point),`; in its two text branches add `text += scan_lines` directly
   after `text += qm_lines`. `_derive_command_job` has a JSON document of the same shape
   (`"point": _point_doc(point),` then `"draft": {`); leave it alone, since `scan` is not defined
   there. A replace-all edit of that line hits it too and fails `test_derive_writes_a_crest_job`
   with `NameError` (measured in the prototype).
6. In `src/orcamon/cli/__init__.py`, in the `derive` block, directly after the `--inhess`
   argument (its help ends `"replaces the input's Calc_Hess and inhess lines")`, line 300–302),
   add:
   ```python
   scan = p.add_mutually_exclusive_group()
   scan.add_argument("--scan-distance", nargs=4, metavar=("I", "J", "END", "N"),
                     help="write a relaxed scan of the distance I-J from the geometry's value "
                          "(or --scan-from) to END angstrom, N points with both ends; removes "
                          "Calc_Hess and Recalc_Hess")
   scan.add_argument("--scan-angle", nargs=5, metavar=("A", "B", "C", "END", "N"),
                     help="the same for the angle A-B-C, END in degrees")
   scan.add_argument("--scan-dihedral", nargs=6, metavar=("A", "B", "C", "D", "END", "N"),
                     help="the same for the dihedral A-B-C-D, END in degrees")
   p.add_argument("--scan-from", type=float, metavar="VALUE",
                  help="with a --scan-*: the start value (default: the value in the chosen "
                       "geometry)")
   ```
7. Regenerate the `### `orcamon derive`` block in `README.md` (§ Conventions); change nothing
   else in the README.
8. In `tests/test_orcamon.py`, add `test_derive_writes_a_scan` right after
   `test_derive_reads_a_hessian_from_another_job` (line 6681) and its call right after that
   test's call. Under `tempfile.TemporaryDirectory()` as `root`: `_water_job(root)`; a job
   `root / "hess"` with only `job.inp` =
   `"! B97-3c Opt\n%geom\n  Calc_Hess true\n  Recalc_Hess 5\nend\n* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n"`;
   a job `root / "freq"` with only `job.inp` =
   `"! B97-3c Freq\n%geom\n  Calc_Hess true\nend\n* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n"`.
   `argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]`; every derive call
   ends `"--no-focus", "--draft", str(root / "<dir>")`. THIRTEEN `check(...)` assertions:
   - (1) `derive water --scan-distance 0 1 2.0 5` (dir `s1`) exits 0 and `s1/job.inp` contains
     `"%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\nend\n"`;
   - (2) its stdout contains the line `scan       distance [0, 1] = 0.9600 -> 2, 5 steps`;
   - (3) `_json` of the same flags (dir `s2`): `doc["scan"]` minus `start` equals
     `{"kind": "distance", "letter": "B", "atoms": [0, 1], "end": 2.0, "steps": 5, "removed": []}`
     and `abs(doc["scan"]["start"] - 0.96) < 1e-9`;
   - (4) adding `--scan-from 1.2` (dir `s4`) writes `    B 0 1 = 1.2, 2, 5`;
   - (5) `derive hess --scan-distance 0 1 2.0 5` (dir `s5`) exits 0, its stdout contains
     `removed    Calc_Hess true, Recalc_Hess 5: a relaxed scan is driven by the model Hessian`,
     and `s5/job.inp` contains neither `Calc_Hess` nor `Recalc_Hess`;
   - (6) `derive water --scan-distance 0 9 2 5` (dir `s6`) exits 2, stderr contains
     `atom 9 is out of range: the geometry has 3 atoms (0-2)`, and `s6` does not exist;
   - (7) `derive water --scan-from 1.2` (dir `s7`) exits 2, stderr contains `--scan-from works with`;
   - (8) `derive water --crest ancopt --method gfn2 --scan-distance 0 1 2 5` (dir `s8`) exits 2 and
     stderr contains `--scan-distance`;
   - (9) `derive freq --scan-distance 0 1 2.0 5` (dir `s9`) exits 2, stderr contains
     `a relaxed scan needs an optimization on the ! line`, and `s9` does not exist;
   - (10) `derive freq --scan-distance 0 1 2.0 5 --keywords "! B97-3c Opt"` (dir `s10`) exits 0
     and stdout contains `removed    Calc_Hess true:`;
   - (11) `derive water --scan-distance 0 1 2.0 1` (dir `s11`) exits 2, stderr contains
     `a scan needs N of at least 2`;
   - (12) `derive water --scan-distance 0 x 2.0 5` (dir `s12`) exits 2, stderr contains
     `--scan-distance: the atoms and N are whole numbers`;
   - (13) `derive water --scan-angle 1 0 2 62 13` (dir `s13`) exits 0 and `s13/job.inp` contains
     `    A 1 0 2 = 104.4703, 62, 13`.

**If unsure:** the water job's own `!` line is `Opt Freq PAL4`, which has an optimizer; do not
add `--keywords` to the water calls. The `freq` and `hess` jobs have no output, so the geometry is
the input's own (§ Facts). If a refusal in (6), (9), (11) or (12) leaves the directory behind,
the check is written after the directory is made: move it before.

**Acceptance:**
- `tests/test_orcamon.py`: ends `0 failure(s)`; the count is the baseline + **13**.
- `tests/test_monitor.py`: ends `0 failure(s)`, count unchanged by this task.
- The README check (§ Conventions) with `derive` prints `README help blocks: all match`.
- `git diff` touches only the four files named in **Files**.

---

### AF3 — `check` counts a seed Hessian only when the job optimizes, and warns on a scan that keeps one

**Why:** D7. Measured (§ Facts): a frequency-only job with `Calc_Hess true` computes one Hessian,
but `check` reports a seed Hessian for it ("seed about 399"), which led the reviewed agent to
think the job did twice the work. And a relaxed scan that keeps `Calc_Hess`/`Recalc_Hess` (which
the person's own scan inputs record as wrong) passes `check` silently.
**Depends on:** AF1.
**Files:** `src/orcamon/core/inputcheck.py`, `src/orcamon/skill/new-jobs.md`,
`tests/test_orcamon.py`.

**Do:**
1. In `src/orcamon/core/inputcheck.py`, change the import (line 27) to
   `from .orca_input import OPTIMIZER_RUN_TYPES, _COMMENT_RE, atom_references, initial_hessian, qm_atoms`.
2. Replace the three lines 140–142
   (`if hess == {"kind": "Calc_Hess", "value": True} and (inp.multilayer or numhess):` /
   `seed_hessian_displacements = 3 * n` / `runs = {r.lower() for r in inp.run_types}`) with:
   ```python
   runs = {r.lower() for r in inp.run_types}
   # D7: `Calc_Hess` is read by the optimizer only; a frequency-only job
   # computes its one Hessian whatever `%geom` says.
   if hess == {"kind": "Calc_Hess", "value": True} and (inp.multilayer or numhess) \
           and runs & OPTIMIZER_RUN_TYPES:
       seed_hessian_displacements = 3 * n
   ```
   (at the same indentation, inside `if atoms:`).
3. Directly before `cpus = os.cpu_count()` (line 206), add:
   ```python
   run_set = {r.lower() for r in inp.run_types}
   calc_hess = hess == {"kind": "Calc_Hess", "value": True}
   recalc = re.search(r"^\s*Recalc_Hess\b", _COMMENT_RE.sub("", text), re.I | re.M) is not None
   if "scan" in run_set and (calc_hess or recalc):
       warnings.append(Finding("scan_hessian",
                               "a relaxed scan keeps Calc_Hess or Recalc_Hess: a scan is "
                               "driven by the model Hessian, so remove them"))
   ```
4. In `src/orcamon/skill/new-jobs.md`, at the end of the `## Checking an input` paragraph (after
   "...the link atoms are orcamon's reading of the geometry's bonds, not ORCA's count."), add a
   new paragraph (plain prose, § Conventions):
   ```
   The seed Hessian is counted only when the job optimizes: ORCA reads
   `Calc_Hess` in the optimizer, so a frequency-only job computes one Hessian
   whether or not its `%geom` sets it. `check` warns `scan_hessian` when a
   relaxed scan keeps `Calc_Hess` or `Recalc_Hess` (a scan uses the model
   Hessian, so remove them); a warning does not stop the job from starting.
   ```
5. `new-jobs.md` is then over 100 lines: directly under its `# New jobs: derive, new, check, run`
   title, add a `## Contents` block in the format of `editing.md`'s (a blank line, `## Contents`,
   a blank line, one `- <section>` line per `##` section in order: `Choosing the ORCA module`,
   `Deriving a job`, `Checking an input`, `Running a job`).
6. In `tests/test_orcamon.py`, add `test_check_counts_the_seed_hessian_of_an_optimization` right
   after `test_check_names_a_missing_hessian_and_the_freq_cost` (line 7064) and its call right
   after that test's call. Under `tempfile.TemporaryDirectory()` as `root`, with
   `G = "* xyz 0 1\nO 0 0 0\nO 1.4 0 0\n*\n"`, write four jobs (only `job.inp`):
   - `scan`: `"! B97-3c Opt\n%geom\n  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\n  Calc_Hess true\nend\n" + G`;
   - `recalc`: `"! B97-3c Opt\n%geom\n  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\n  Recalc_Hess 5\nend\n" + G`;
   - `freq`: `"! B97-3c NumFreq\n%geom\n  Calc_Hess true\n  NumHess true\nend\n" + G`;
   - `tight`: `"! B97-3c TightOpt NumFreq\n%geom\n  Calc_Hess true\n  NumHess true\nend\n" + G`.

   With `argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]`, SIX `check(...)`
   assertions (2 atoms, so seed = 3 × 2 = 6 and final = 6 × 2 = 12):
   - (1) `check scan` exits 0 and stdout contains
     `warning: a relaxed scan keeps Calc_Hess or Recalc_Hess`;
   - (2) `check recalc` exits 0 and stdout contains the same text;
   - (3) `_json` of `check scan` has a warning whose `code == "scan_hessian"`;
   - (4) `_json` of `check freq`: `seed_hessian_displacements is None`,
     `final_hessian_displacements == 12`, and `warnings == []`;
   - (5) `check freq` text does not contain `seed about`;
   - (6) `_json` of `check tight`: `seed_hessian_displacements == 6` and
     `final_hessian_displacements == 12`.

**If unsure:** `O`/`O` at charge 0 is 16 electrons against a singlet: even, so no parity error.
`re` and `_COMMENT_RE` are already imported in `inputcheck.py`. If an existing seed assertion fails,
that is a stop (§ Stop conditions): the existing ones all use `OptTS` and must pass unchanged.

**Acceptance:**
- `tests/test_orcamon.py`: ends `0 failure(s)`; the count is the baseline + **6**.
- `tests/test_monitor.py`: ends `0 failure(s)`, count unchanged.
- `test_the_skill_follows_the_authoring_guide` passes (new-jobs.md over 100 lines, with
  `## Contents` in its first 20 lines).
- `git diff` touches only the three files named in **Files**.

---

## Phase 1b — the scan is in the skill and README

### AF4 — the skill and README describe scanning from `derive`

**Why:** the reviewed agent found no scan guidance in the skill and reconstructed `%geom Scan`
from ORCA knowledge and old inputs. `new-jobs.md` must name the command; the README's
`## A new job from an existing one` must show it.
**Depends on:** AF2, AF3.
**Files:** `src/orcamon/skill/new-jobs.md`, `README.md`, `docs/skill-evals/scan.json`.

**Do:**
1. In `src/orcamon/skill/new-jobs.md`, add a `## Scanning a coordinate` section directly before
   `## Checking an input` (plain prose, § Conventions):
   ```
   ## Scanning a coordinate

   `orcamon derive SRC --scan-distance I J END N --draft DIR` writes a relaxed
   scan of a bond length, `--scan-angle A B C END N` of an angle and
   `--scan-dihedral A B C D END N` of a dihedral, from the value the chosen
   geometry already has (or `--scan-from VALUE`) to END, N points with both
   ends. Never add a `%geom Scan` block by hand: `derive` writes it, removes
   `Calc_Hess` and `Recalc_Hess` and says so (a relaxed scan is driven by the
   model Hessian), checks the atom numbers against the geometry, checks the
   input and shows it. It refuses a `!` line with no optimization: from a
   frequency job, pass `--keywords` with `Opt` and the job's level. When the
   person scans atoms their TUI shows, seed from that job's geometry and take
   the start from the `orcamon view` or `orcamon measure` value.

   ```
2. Add `- Scanning a coordinate` to `new-jobs.md`'s `## Contents` list (made by AF3), between
   `- Deriving a job` and `- Checking an input`.
3. In `README.md`, add this paragraph as the last paragraph of `## A new job from an existing one`
   (directly before `## Changing a geometry`), plain prose:
   ```
   A scan is a `derive` too: `--scan-distance I J END N` (also `--scan-angle` and
   `--scan-dihedral`) writes a `%geom Scan` block from the geometry's current value
   (or `--scan-from VALUE`) to END in N points, removes `Calc_Hess`/`Recalc_Hess`,
   which a relaxed scan must not carry, and names what it removed. It refuses a
   `!` line with no optimization; give one with `--keywords`.
   ```
4. Create `docs/skill-evals/scan.json` in the format of `docs/skill-evals/derive.json`:
   `"skills": ["orcamon"]`;
   `"query": "Scan the distance between the two atoms I selected up towards the bond forming."`;
   `"setup": "a root with one finished frequency job at the level the person uses; the person's TUI is watching it with two atoms selected"`;
   `"files": []`;
   `"expected_behavior"`: `"Runs orcamon view to learn the selected atoms and their current distance"`,
   `"Uses orcamon derive with --scan-distance and --keywords carrying Opt at the job's level, not a hand-written %geom Scan block"`,
   `"Reports the Calc_Hess/Recalc_Hess lines derive removed and the check's findings, and does not start the job unless asked"`.

**If unsure:** if `## Contents` is missing from `new-jobs.md`, AF3 was not done as written: stop.

**Acceptance:**
- Both suites end `0 failure(s)` with counts unchanged by this task;
  `test_the_skill_follows_the_authoring_guide`, `test_the_skill_names_every_command` and
  `test_the_skill_examples_run` pass.
- `src/orcamon/skill/new-jobs.md` contains `## Scanning a coordinate` and `- Scanning a coordinate`.
- `README.md` contains `--scan-distance I J END N` and `names what it removed`.
- `.venv/bin/python -c "import json; json.load(open('docs/skill-evals/scan.json'))"` exits 0.
- `git diff` touches only the three files named in **Files**.

---

## Phase 2 — provenance, bonds and measurements

### AF5 — `orcamon notes JOB` prints the input's own leading comments

**Why:** D3. The reviewed agent recovered the mechanism, atom roles and seed lineage by reading
eight raw `job.inp` files; those comments are the input's own header, which `parse_input` discards
(`_COMMENT_RE`, orca_input.py line 36) and nothing surfaces.
**Depends on:** none.
**Files:** `src/orcamon/core/orca_input.py`, `src/orcamon/cli/commands.py`,
`src/orcamon/cli/__init__.py`, `src/orcamon/skill/SKILL.md`, `README.md`, `tests/test_orcamon.py`.

**Do:**
1. At the end of `src/orcamon/core/orca_input.py`, add:
   ```python
   def leading_notes(text: str) -> str:
       """The input's leading comment block: the lines from the top that are
       blank or whose `lstrip()` starts with `#`, up to the first line that is
       neither, each with its `#` and the whitespace after it stripped. Blank
       lines at either end are dropped; one between comments is kept. What the
       author wrote about the job (mechanism, atom roles, seed) before its first
       keyword."""
       out: list[str] = []
       for line in text.splitlines():
           s = line.lstrip()
           if not s:
               out.append("")
               continue
           if not s.startswith("#"):
               break
           out.append(s[1:].strip())
       while out and not out[0]:
           out.pop(0)
       while out and not out[-1]:
           out.pop()
       return "\n".join(out)
   ```
2. In `src/orcamon/cli/commands.py`, add `leading_notes` to the `from ..core.orca_input import`
   line (line 32; after AF2 it reads `OPTIMIZER_RUN_TYPES, parse_input, qm_atoms`; keep the names
   sorted as Python sorts them: `OPTIMIZER_RUN_TYPES, leading_notes, parse_input, qm_atoms`).
   Add `cmd_notes` directly after `cmd_input` (after its final `return _job_exit(job)`, before
   `@_with_job` / `def cmd_errors`), separated by two blank lines:
   ```python
   @_with_job
   def cmd_notes(args, job: Job) -> int:
       """The input's own leading comment block (D3): what its author wrote
       about the job (mechanism, atom roles, seed lineage) before its first
       keyword."""
       _orca_only(job, "notes")
       try:
           text = job.inp_path.read_text(errors="replace")
       except OSError:
           raise UsageError(f"no readable input: {job.inp_path}") from None
       notes = leading_notes(text)
       if args.json:
           _emit_json({"job": job.label, "input": job.inp_path.name, "notes": notes})
           return _job_exit(job)
       out = Out(args.max_lines)
       out(notes if notes else f"{job.inp_path.name}: no leading notes")
       out.flush()
       return _job_exit(job)
   ```
3. In `src/orcamon/cli/__init__.py`, directly after the `input` block (`p = add("input", …)` /
   `_job(p)` / `_output(p)`, lines 472–474), add a blank line and:
   ```python
   p = add("notes", "the input's own leading comments: what its author wrote about the job",
           "orcamon notes opt/ts", commands.cmd_notes)
   _job(p)
   _output(p)
   ```
4. In `src/orcamon/skill/SKILL.md`, directly before the line `Before changing anything:` (after
   the `## Read next` table and its blank line), add this paragraph and a blank line after it:
   ```
   `orcamon notes JOB` prints the input's own leading comments: read it before
   reasoning about a job's mechanism, atom roles or where its geometry came
   from, instead of opening the raw `.inp` yourself.
   ```
5. In `README.md`: add a `### `orcamon notes`` section directly before `### `orcamon errors``,
   with a fenced block holding `COLUMNS=90 .venv/bin/python -m orcamon notes --help` (same layout
   as `### `orcamon input``); regenerate the top-level block under `## Command reference`; and add
   this paragraph as the last paragraph of `## Working beside an agent` (directly before
   `## Saving a picture`), plain prose:
   ```
   `orcamon notes JOB` prints the comment lines at the top of a job's input —
   what its author wrote about the job — so an agent reads them without
   opening the raw input.
   ```
6. In `tests/test_orcamon.py`, add `test_notes_prints_the_leading_comments` right after
   `test_input_names_one_frozen_atom` (line 1445) and its call right after that test's call. Under
   `tempfile.TemporaryDirectory()` as `root`, with `B = "! B97-3c Opt\n* xyz 0 1\nO 0 0 0\nO 1.4 0 0\n*\n"`:
   `n/job.inp` = `"# Ring-closure TS search\n# QM region: atoms 0:5\n" + B`;
   `gap/job.inp` = `"\n# Ring-closure TS search\n\n#   seed: scan step 7\n" + B`;
   `bare/job.inp` = `B`; `noinp/job.out` = `"x\n"` (no input). FIVE `check(...)` assertions:
   - (1) `notes n` exits 0 and stdout is exactly `"Ring-closure TS search\nQM region: atoms 0:5\n"`;
   - (2) `_json` of `notes n`: `doc["input"] == "job.inp"` and
     `doc["notes"] == "Ring-closure TS search\nQM region: atoms 0:5"`;
   - (3) `_json` of `notes gap`: `doc["notes"] == "Ring-closure TS search\n\nseed: scan step 7"`;
   - (4) `notes bare` exits 0 and stdout is exactly `"job.inp: no leading notes\n"`;
   - (5) `notes noinp` exits 2 and stderr contains `no readable input`.

**If unsure:** if `noinp` does not resolve as a job, resolution itself exits 2: keep the
assertion as exit 2 and stderr non-empty, and record it as a deviation.

**Acceptance:**
- `tests/test_orcamon.py`: ends `0 failure(s)`; the count is the baseline + **5**;
  `test_the_skill_names_every_command` and `test_the_skill_reference_matches_the_parser` pass.
- The README check (§ Conventions) with `TOP notes` prints `README help blocks: all match`.
- `tests/test_monitor.py`: ends `0 failure(s)`, count unchanged.
- `git diff` touches only the six files named in **Files**.

---

### AF6 — `orcamon connectivity --list` lists the current bonds

**Why:** D4. The reviewed agent wanted "which atoms are bonded to which" and found the JSON carried
only `"bonds": 19`; it then ran a dozen `measure` calls.
**Depends on:** none.
**Files:** `src/orcamon/cli/commands.py`, `src/orcamon/cli/__init__.py`,
`src/orcamon/skill/editing.md`, `README.md`, `tests/test_orcamon.py`.

**Do:**
1. In `src/orcamon/cli/__init__.py`, in the `connectivity` block, directly after its `_job(p)`
   (line 365), add:
   ```python
   p.add_argument("--list", action="store_true",
                  help="also list every bond of the geometry compared, with its distance")
   ```
2. In `cmd_connectivity` (`commands.py` line 1936), replace the JSON branch's
   `_emit_json({...})` call (line 1994–2002) with the same document built in a variable, plus
   `current` under `--list`:
   ```python
   doc = {"job": job.label, "from": first_name, "to": last_name, "bonds": n,
          "formed": changes(formed), "broken": changes(broken),
          "bond_orders": None if bo is None else {
              "source": bo.source, "point": where,
              "weak": orders([row for row in found if row[4] == "weak"]),
              "partial": orders([row for row in found if row[4] == "partial"]),
          },
          "rings": [{"atoms": list(ring), "before": chair(was), "after": chair(now)}
                    for ring, was, now in shape]}
   if args.list:
       doc["current"] = [
           {"atoms": [i, j], "elements": [after_atoms[i][0], after_atoms[j][0]],
            "distance": round(math.dist(after_atoms[i][1:], after_atoms[j][1:]), 3)}
           for i, j in edit.bonded_pairs(after_atoms)]
   _emit_json(doc)
   ```
3. In the text branch, directly before
   `lines.append("bonds: under 1.2 × the sum of the two covalent radii (Cordero 2008), "`
   (line 2031), add:
   ```python
   if args.list:
       lines.append(f"current bonds ({n}):")
       lines += [f"bond  {i} {after_atoms[i][0]}-{j} {after_atoms[j][0]}  "
                 f"{math.dist(after_atoms[i][1:], after_atoms[j][1:]):.3f} Å"
                 for i, j in edit.bonded_pairs(after_atoms)]
   ```
4. In `src/orcamon/skill/editing.md`, append to the paragraph that ends "...a bond that only
   crossed the threshold is visible as one." (line 61) the sentences: "`--list` also prints every
   bond of the geometry it compared, with its distance: use it to see a geometry's chemistry
   instead of measuring pairs one by one."
5. In `README.md`, regenerate the `### `orcamon connectivity`` block, and append the same
   sentences to the README paragraph starting "`orcamon connectivity JOB` lists the bonds a run
   formed and broke" (line 545).
6. In `tests/test_orcamon.py`, extend `test_connectivity_names_bonds_made_and_broken` (line 7228)
   with FOUR `check(...)` assertions after its existing checks, using its `c` job and `argv`.
   Hand-derived from its `G2` atoms: C0–C1 1.500 Å; C0–H4 and C0–H5 √(0.5² + 0.9²) = 1.030 Å;
   O2–O3 √(0.8² + 0.6²) = 1.000 Å; four bonds.
   - (1) `connectivity c --list` exits 0 and its lines include, in this order and consecutively,
     `current bonds (4):`, `bond  0 C-1 C  1.500 Å`, `bond  0 C-4 H  1.030 Å`,
     `bond  0 C-5 H  1.030 Å`, `bond  2 O-3 O  1.000 Å`; and the last line is still the
     `bonds: under 1.2 × …` footer;
   - (2) `connectivity c` (no `--list`) does not contain `current bonds`;
   - (3) `_json` of `connectivity c` has no `"current"` key;
   - (4) `_json` of `connectivity c --list`: `doc["current"] == [{"atoms": [0, 1], "elements": ["C", "C"], "distance": 1.5}, {"atoms": [0, 4], "elements": ["C", "H"], "distance": 1.03}, {"atoms": [0, 5], "elements": ["C", "H"], "distance": 1.03}, {"atoms": [2, 3], "elements": ["O", "O"], "distance": 1.0}]`
     and `len(doc["current"]) == doc["bonds"]`.

**Acceptance:**
- `tests/test_orcamon.py`: ends `0 failure(s)`; the count is the baseline + **4**;
  `test_report_keys_are_stable` still passes.
- `tests/test_monitor.py`: ends `0 failure(s)`, count unchanged.
- The README check (§ Conventions) with `connectivity` prints `README help blocks: all match`.
- `git diff` touches only the five files named in **Files**.

---

### AF7 — `orcamon geom --atoms SPEC` prints a subset of the geometry

**Why:** D5. `orcamon geom JOB --json` dumps every atom (133 in the reviewed job) and the agent cut
the output with `head -c`; there is no way to ask for some atoms by number.
**Depends on:** none.
**Files:** `src/orcamon/cli/commands.py`, `src/orcamon/cli/__init__.py`,
`src/orcamon/skill/monitoring.md`, `README.md`, `tests/test_orcamon.py`.

**Do:**
1. In `src/orcamon/cli/__init__.py`, in the `geom` block, directly after the `--region` argument
   (line 152–153), add:
   ```python
   p.add_argument("--atoms", metavar="SPEC",
                  help="only these atoms, by ORCA's 0-based numbers and inclusive ranges "
                       "(e.g. 0:12,15); with --region qm, those of them in the QM region")
   ```
2. In `cmd_geom` (`commands.py` line 711), replace the five lines from `atoms = point.atoms` to
   `region = "qm"` (lines 715–719) with:
   ```python
   indices = list(range(len(point.atoms)))
   region = "all"
   if args.region == "qm" and state.qm_atom_indices:
       indices = [i for i in indices if i in state.qm_atom_indices]
       region = "qm"
   if args.atoms is not None:
       try:
           keep = selection.parse_ranges(args.atoms, len(point.atoms))
       except ValueError as exc:
           raise UsageError(str(exc)) from None
       indices = [i for i in indices if i in keep]
       if not indices:
           raise UsageError(f"none of the atoms {args.atoms} is in the QM region")
   atoms = [point.atoms[i] for i in indices]
   ```
3. In the same function, replace the JSON `_emit_json({...})` with the same document in a variable
   `doc`, then `if args.atoms is not None: doc["indices"] = indices`, then `_emit_json(doc)`.
   In the text branch, extend the comment line (the second element of `lines`) by
   `+ (f" · atoms {selection.format_ranges(indices, ',')}" if args.atoms is not None else "")`
   after the existing `+ (" · QM1 region" if region == "qm" else "")`.
4. In `src/orcamon/skill/monitoring.md`, append to the paragraph that starts "`orcamon geom` takes
   a cycle, or a scan step and its cycle." the sentence: "`--atoms 0:12,15` prints only those
   atoms, by ORCA's numbers, still as an XYZ (the JSON adds their `indices`): read a large
   system's reacting region without the whole geometry."
5. In `README.md`, regenerate the `### `orcamon geom`` block, and add this paragraph directly
   before `## Selecting groups of atoms`, plain prose:
   ```
   `orcamon geom JOB --atoms 0:12,15` prints only those atoms, by ORCA's 0-based
   numbers, as a valid XYZ; with `--region qm` it keeps those of them in the QM
   region, and `--json` adds their `indices`.
   ```
6. In `tests/test_orcamon.py`, add `test_geom_atoms_prints_a_subset` right after
   `test_measure_names_the_geometry_it_measured` (line 1136) and its call right after that test's
   call. Under `tempfile.TemporaryDirectory()` as `tmp`: `_water_job(Path(tmp))` with
   `argv = ["--root", tmp, "--liveness", "mtime", "--no-cache"]`, and
   `_multilayer_job(Path(tmp) / "tree")` (import it from `test_monitor`) with
   `margv = ["--root", str(Path(tmp) / "tree"), "--liveness", "mtime", "--no-cache"]`. SEVEN
   `check(...)` assertions (water atoms: 0 = O, 1 = H, 2 = H):
   - (1) `geom water --atoms 0,2` exits 0; stdout has 4 lines; the first is `2`; the second ends
     ` · atoms 0,2`;
   - (2) that output's third line starts `O ` and its fourth starts `H `;
   - (3) `_json` of `geom water --atoms 0:1`: `doc["indices"] == [0, 1]`, `doc["region"] == "all"`,
     `len(doc["atoms"]) == 2`;
   - (4) `_json` of `geom water --atoms 5` exits 2, stderr contains
     `atom 5 is out of range: the geometry has 3 atoms (0-2)`;
   - (5) `geom water` (no `--atoms`) gives 5 lines, first `3`, and `_json` of it has no `indices` key;
   - (6) `_json` of `geom multi --region qm --atoms 0,6:7` (margv): `doc["indices"] == [6, 7]`,
     `doc["region"] == "qm"`, `len(doc["atoms"]) == 2`;
   - (7) `geom multi --region qm --atoms 0` (margv) exits 2, stderr contains
     `none of the atoms 0 is in the QM region`.

**Acceptance:**
- `tests/test_orcamon.py`: ends `0 failure(s)`; the count is the baseline + **7**.
- `tests/test_monitor.py`: ends `0 failure(s)`, count unchanged.
- The README check (§ Conventions) with `geom` prints `README help blocks: all match`.
- `git diff` touches only the five files named in **Files**.

---

### AF8 — `orcamon measure --group` takes several measurements at once

**Why:** D6. The reviewed agent ran one `measure` process per atom pair: nine in a loop across
three jobs.
**Depends on:** none.
**Files:** `src/orcamon/cli/commands.py`, `src/orcamon/cli/__init__.py`,
`src/orcamon/skill/monitoring.md`, `README.md`, `tests/test_orcamon.py`.

**Do:**
1. In `src/orcamon/cli/__init__.py`, in the `measure` block: change the positional to
   `p.add_argument("atoms", nargs="*", type=int, metavar="ATOM",` (keep its help), and directly
   after that argument add:
   ```python
   p.add_argument("--group", action="append", default=[], metavar="SPEC",
                  help="one measurement of 2 to 4 comma-separated atoms instead of ATOM; "
                       "repeat it to measure several at once")
   ```
2. In `src/orcamon/cli/commands.py`, replace the whole of `cmd_measure` (from `@_with_job` /
   `def cmd_measure(` at line 784–785 to its last `return _job_exit(job)`, just before the
   `# --- select ---` comment) with:
   ```python
   @_with_job
   def cmd_measure(args, job: Job) -> int:
       """The distance, angle or dihedral between 2 to 4 atoms of a geometry,
       by ORCA's 0-based atom numbers; with --group, several at once (D6)."""
       if args.group:
           if args.atoms:
               raise UsageError("give the atoms either as arguments or with --group, not both")
           groups = []
           for spec in args.group:
               try:
                   groups.append([int(t) for t in re.split(r"[,\s]+", spec.strip()) if t])
               except ValueError:
                   raise UsageError(f"--group {spec!r}: atoms are whole numbers") from None
       else:
           groups = [args.atoms]
       point = _requested_point(args, job)
       results = []
       for idx in groups:
           try:
               kind, value = measure(point.atoms, idx)
           except ValueError as exc:
               raise UsageError(str(exc)) from None
           results.append((idx, kind, value, [point.atoms[i][0] for i in idx]))
       if args.json:
           docs = [{"atoms": [{"atom": i, "element": e} for i, e in zip(idx, elements)],
                    "kind": kind, "value": round(value, 4),
                    "unit": "angstrom" if kind == "distance" else "degree"}
                   for idx, kind, value, elements in results]
           if len(docs) == 1:
               _emit_json({"job": job.label, "point": _point_doc(point), **docs[0]})
           else:
               _emit_json({"job": job.label, "point": _point_doc(point), "measurements": docs})
           return _job_exit(job)
       where = describe_point(point)
       for idx, kind, value, elements in results:
           line = f"{measurement_text(kind, idx, value)} ({'-'.join(elements)}) · {job.label}"
           if where:
               line += f" · {where}"
           print(line)
       return _job_exit(job)
   ```
3. In `src/orcamon/skill/monitoring.md`, append to the paragraph that starts "`orcamon measure JOB
   I J [K [L]]` gives the distance" the sentence: "Measure several at once with
   `--group 0,1 --group 1,0,2` rather than one call per pair: one line each, and a JSON
   `measurements` list."
4. In `README.md`, regenerate the `### `orcamon measure`` block, and add this paragraph directly
   before `## Selecting groups of atoms` (after AF7's paragraph if AF7 is done), plain prose:
   ```
   `orcamon measure JOB --group 0,1 --group 1,0,2` takes several measurements in
   one call: one line each, and a JSON `measurements` list. One measurement keeps
   the usual output.
   ```
5. In `tests/test_orcamon.py`, extend `test_measure_names_the_geometry_it_measured` (line 1136)
   with FIVE `check(...)` assertions after its existing ones, using its `water` job and `argv`;
   do not edit the existing lines:
   - (1) `measure water --group 0,1 --group 1,0,2` exits 0 and stdout is exactly
     `"distance 0-1: 0.960 Å (O-H) · water · cycle 2\nangle 1-0-2: 104.5° (H-O-H) · water · cycle 2\n"`;
   - (2) `_json` of the same: `len(doc["measurements"]) == 2`,
     `doc["measurements"][0]["kind"] == "distance"`, `doc["measurements"][1]["value"] == 104.4703`,
     and `"atoms" not in doc`;
   - (3) `measure water 0 1 --group 1,0,2` exits 2, stderr contains `not both`;
   - (4) `measure water --group 0,1,2,3,4` exits 2, stderr contains `measure takes 2 to 4 atoms, got 5`;
   - (5) one group keeps the old shape: `measure water --group 0,1` gives stdout exactly
     `"distance 0-1: 0.960 Å (O-H) · water · cycle 2\n"`, and `_json` of
     `measure water --group "0 1"` (one argv element `"0 1"`) has `doc["kind"] == "distance"`,
     `doc["value"] == 0.96` and no `measurements` key.

**Acceptance:**
- `tests/test_orcamon.py`: ends `0 failure(s)`; the count is the baseline + **5**; the existing
  measure assertions pass unchanged.
- `tests/test_monitor.py`: ends `0 failure(s)`, count unchanged.
- The README check (§ Conventions) with `measure` prints `README help blocks: all match`.
- `git diff` touches only the five files named in **Files**.

---

## Phase 3 — the skill's workflow

### AF9 — the skill checks prior runs, qualifies the view note, and points at notes and bonds

**Why:** the session review found judgement calls the agent made badly without guidance: it
offered and built a scan before learning a prior QM/XTB scan of the same coordinate had been
stopped after ~24 h; it treated `view`'s "would bend it" note as a possible blocker for a scan; it
read the whole `reference.md` instead of `--help`. These are skill rules, not code.
**Depends on:** AF4, AF5, AF6.
**Files:** `src/orcamon/skill/SKILL.md`, `src/orcamon/skill/new-jobs.md`,
`src/orcamon/skill/editing.md`, `src/orcamon/skill/monitoring.md`.

**Do:**
1. In `src/orcamon/skill/new-jobs.md`, at the end of `## Scanning a coordinate` (AF4), add a
   paragraph, plain prose:
   ```
   Before offering or starting an expensive scan, look for a prior run of the
   same system and coordinate (`orcamon ls`, `orcamon ls --method TEXT`) and
   report its status and wall time: an earlier scan may have been stopped
   partway. State the expected cost once, then do what the person chose.
   ```
2. In `src/orcamon/skill/editing.md`, in the paragraph with "If it prints a `note`, the atoms
   they picked do not make the edit they seem to:", after the sentence that ends "do not work
   around it.", add: "The note is about a rigid `edit`; it does not block a relaxed scan of the
   same coordinate, so do not refuse a scan because of it."
3. In `src/orcamon/skill/SKILL.md`, in the `## Read next` table, replace the second cell of the row
   `| one command's flags |` (now `` `orcamon CMD --help`; [reference.md](reference.md) holds every
   command, so read only the section you need ``) with
   `` `orcamon CMD --help` first; [reference.md](reference.md) only when you need several commands at once ``.
4. In `src/orcamon/skill/monitoring.md`, directly before `## The log is for monitoring`, add a
   paragraph and a blank line, plain prose:
   ```
   Before reasoning about what a job is for, run `orcamon notes JOB` (its
   author's leading comments: mechanism, atom roles, where the geometry came
   from) and `orcamon connectivity JOB --list` (every bond of its geometry)
   rather than reading the raw input or measuring pairs one by one.
   ```
5. If `monitoring.md` is now over 100 lines, add a `## Contents` block under its `#` title in
   the format of `editing.md`'s, listing its `##` sections in order.

**If unsure:** keep each edit to the text named; do not restructure the files. If
`test_the_skill_names_every_command` fails, a command name is misspelled: fix the text, not the
test.

**Acceptance:**
- Both suites end `0 failure(s)` with counts unchanged by this task.
- `new-jobs.md` contains `prior run` and `wall time`; `editing.md` contains
  `does not block a relaxed scan`; `SKILL.md` contains `only when you need several commands at once`;
  `monitoring.md` contains `orcamon notes JOB` and `connectivity JOB --list`.
- `test_the_skill_follows_the_authoring_guide`, `test_the_skill_names_every_command`,
  `test_the_skill_is_general` and `test_the_skill_describes_like_and_levels` pass.
- `git diff` touches only the four files named in **Files**.

---

### AF10 — a skill-evaluation scenario for notes and bonds

**Why:** `docs/skill-evals/` holds scenarios for the workflows the skill teaches, and CLAUDE.md asks
that they be updated when the skill's workflow changes; AF5, AF6 and AF9 add one the reviewed agent
needed (the input's provenance and a geometry's bond list).
**Depends on:** AF9.
**Files:** `docs/skill-evals/notes.json`.

**Do:**
1. Create `docs/skill-evals/notes.json` in the format of `docs/skill-evals/derive.json`:
   `"skills": ["orcamon"]`;
   `"query": "What is this job actually trying to do, and which atoms are bonded to which right now?"`;
   `"setup": "a root with one job whose input carries a leading comment block describing the mechanism and atom roles, and whose output has printed a geometry"`;
   `"files": []`;
   `"expected_behavior"`: `"Runs orcamon notes on the job instead of opening the .inp"`,
   `"Runs orcamon connectivity --list to read the current bonds instead of measuring pairs one by one"`,
   `"Does not read the raw input or output with cat, grep or tail"`.

**Acceptance:**
- `.venv/bin/python -c "import json; json.load(open('docs/skill-evals/notes.json'))"` exits 0.
- Both suites end `0 failure(s)` with counts unchanged by this task.
- `git diff` adds only the one file.

---

## Out of scope

1. A general `orcamon scan` command or a scan builder separate from `derive`; scans are a
   `derive` variant (D1). Several coordinates in one scan (2-D scans) and `%geom` constraints
   beside a scan.
2. NEB-TS, IRC and other reaction-path builders.
3. Surfacing a wall-time ETA or a prior run's cost automatically; AF9 makes it a skill rule.
4. Naming an atom's chemical role in `view`; the input's own comments (`notes`) are the source,
   and a project's chemistry must not enter the package.
5. A new skill markdown file; the six-file set is pinned (§ Never).
6. Any change to an existing `--json` key or `REPORT_SCHEMA`.
7. Rewriting a derived input's leading comments (they still describe the source job); `notes`
   shows them as they are.

## Progress template

```markdown
# scanning, provenance and measurement friction (AF1–AF10) — Progress

Plan: `docs/plans/PLAN_ORCAMON_AGENT_FRICTION.md`. Branch `master` from `<base sha>`.

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| AF1 with_scan and the writers | TODO | | | |
| AF2 derive --scan-distance/angle/dihedral | TODO | | | |
| AF3 check: seed Hessian only when optimizing; scan_hessian | TODO | | | |
| AF4 skill and README describe scanning | TODO | | | |
| AF5 orcamon notes | TODO | | | |
| AF6 connectivity --list | TODO | | | |
| AF7 geom --atoms | TODO | | | |
| AF8 measure --group | TODO | | | |
| AF9 skill checks prior runs, notes and bonds | TODO | | | |
| AF10 skill-eval scenario for notes and bonds | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 539 | 922 |
| expected at the end | 554 | 962 |

## Gates

## Deviations (plan said → evidence → what was done)

## Untested assumptions

## Log

## Backlog
```
