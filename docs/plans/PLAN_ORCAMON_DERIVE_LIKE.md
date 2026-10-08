# orcamon — one geometry at another job's level, and the levels in a tree (DL1–DL4)

**Written:** 2026-10-08. **Verified against:** `master` at `fc4aeac` (both suites run; DL1 and
DL2's source steps prototyped in a scratch worktree of `fc4aeac`, run on synthetic trees and,
read-only with outputs to scratch, on the person's real jobs).
**Branch:** `master` (this repo commits straight to `master`).
**Progress file:** `docs/plans/PLAN_ORCAMON_DERIVE_LIKE_PROGRESS.md` (template at the end).

A review of an agent session (DeepSeek V4.1 Flash in opencode, 2026-10-08) found a simple
request that took 54 tool calls and about 190 KB of tool output: "do a freq calculation at the
selected geometry at the QM/XTB level we have been using; I selected the atoms for the QM
region". The person's TUI showed step 5 of a single-layer `! XTB` relaxed scan. Two things
were missing:
- **No command combines one job's geometry with another job's input.** `derive SCAN
  --qm-atoms 116:132` was refused with "the input has no QMAtoms { } list to change: make the
  job multilayer by hand first". The skill says never to write an input by hand, so the agent
  spent about 40 calls reading inputs, project notes and orcamon's source before it hand-wrote
  the `%qmmm` block anyway.
- **No command says which levels a tree uses.** `ls` prints no method, so the agent grepped
  `.inp` files to find "the level we have been using".

This plan:
- adds `orcamon derive SRC --like TEMPLATE`: SRC's geometry written into TEMPLATE's input
  (method, `%qmmm`, `%geom`, `%pal`, …), for a TEMPLATE of the same system;
- points the refusal at `--like`;
- adds `orcamon ls --method TEXT` (a filter) and `orcamon ls --levels` (one line per method:
  job count and newest job);
- documents all three in the README and the shipped skill, and adds a skill evaluation
  scenario for the session's request.

**The goal a deviation must still meet:**
- the session's request is one `derive` command: the scan's step-5 geometry in the QM/XTB
  job's input, with `--qm-atoms` and `--keywords`, check clean;
- `--like` refuses any TEMPLATE that is not the same system (atom count, element order,
  total charge and multiplicity);
- no existing `--json` key set and no `REPORT_SCHEMA` change.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer, core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_dl/xdg XDG_STATE_HOME=/tmp/orcamon_dl/state XDG_CONFIG_HOME=/tmp/orcamon_dl/config .venv/bin/python tests/test_monitor.py` | 537 `pass` lines, last line `0 failure(s)` | ~2 s |
| CLI, TUI, skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_dl/xdg XDG_STATE_HOME=/tmp/orcamon_dl/state XDG_CONFIG_HOME=/tmp/orcamon_dl/config .venv/bin/python tests/test_orcamon.py` | 895 `pass` lines, last line `0 failure(s)` | ~2 min 25 s; give the bash call a timeout of at least 300000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_dl/xdg /tmp/orcamon_dl/state
/tmp/orcamon_dl/config`. Count `pass` lines by piping a command's output into
`grep -c '^  pass'`. Every task runs both commands. Each task's Acceptance gives the counts it
must end at.

Every test builds a synthetic tree in a temporary directory and reads no real job; the CLI suite
sets `HERDR_ENV=0` because it starts the TUI. A new test function runs only if it is added to the
explicit list in the `if __name__ == "__main__":` block at the bottom of its file.

### Smoke checks

| What it shows | After task | Command (scratch only) | Expected | Time | Who |
|---|---|---|---|---|---|
| the session's request is one command on the real jobs | DL1 | see § Post-run verification | as listed there | ~1 s | planner |
| the real tree's levels, newest first | DL2 | see § Post-run verification | as listed there | ~25 s | planner |

### Post-run verification (planner, not an agent task)

After the run, the planner reads two of the person's finished jobs, read-only, and writes only
under a scratch directory. No program is started.
- Setup: a `PATH` whose first entry is a scratch directory holding guard scripts named `orca`,
  `crest` and `xtb`; each logs its call and exits 1.
- Run with the three `XDG_*` variables set to scratch directories, `--no-cache`,
  `D=/home/madsr2d2/masterThesis/computational/acd_hoo_dock` and `SCRATCH` an empty scratch
  directory.
- The prototype produced every expected value below on 2026-10-08, and the guard log stayed
  empty.

| Command | Expected after the run |
|---|---|
| `.venv/bin/orcamon --no-cache derive $D/scan_dioxirane_angle_fine_gfn2-xtb --step 5 --cycle 6 --like $D/product_b973c-xtb --qm-atoms 116:132 --keywords "! QM/XTB B97-3c ddCOSMO(Water) OptTS Freq TightOpt TightSCF" --draft $SCRATCH/ts --no-focus` | exit 0; lines `QMAtoms 17 -> 17 atoms: {116:132}` and `0 error(s), 0 warning(s) · 133 atoms, 574 electrons, charge -1, multiplicity 1 · numerical Hessian seed about 399, final about 798 displaced gradients`; `$SCRATCH/ts/job.inp` starts `# orcamon draft: …scan_dioxirane_angle_fine_gfn2-xtb · scan step 5 · cycle 6 · input of …product_b973c-xtb`, holds no `refinement of the HOO- addition PRODUCT` line, and keeps the template's `%QMMM`, `%geom`, `%pal` blocks and `* xyzfile -1 1 job.xyz` |
| `.venv/bin/orcamon --no-cache --root $D ls --levels` | header `JOBS  NEWEST  METHOD …  NEWEST JOB`; a row whose METHOD is `QM/XTB B97-3c ddCOSMO(Water) TightSCF` with at least 3 jobs and a row `XTB ALPB(water)` with at least 11 (the counts on 2026-10-08) |

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a suite count (`pass` lines or `0 failure(s)`) differs from the task's Acceptance;
- a change would alter an existing `--json` key set or `REPORT_SCHEMA` (`test_report_keys_are_stable`);
- a test outside the ones a task's **Do** names would have to change;
- a fact in § Facts does not hold on the checkout (for example `write_draft`'s signature or
  the refusal message is not as quoted).

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never read, write or run anything in the person's real job directories from a test or a task;
  tests build synthetic trees only. (§ Post-run verification is the planner's.)
- Never start, stop or signal ORCA, xtb or CREST.
- Never change `REPORT_SCHEMA` or an existing `--json` key set. In particular, `derive`'s
  `draft` document gets no new key (D4).
- Never define the same top-level name in both `tests/test_monitor.py` and
  `tests/test_orcamon.py`; a fixture both need lives in `test_monitor.py` and `test_orcamon.py`
  imports it.
- Never add a new root `test_*.py` file.
- Never put an `orcamon …` line in a fenced code block under `src/orcamon/skill/`
  (`test_the_skill_examples_run` executes them).
- Never edit anything outside `/home/madsr2d2/dev/orcamon`.
- Never push.

## Scope

**In scope:** `derive --like` and its refusal message, `ls --method` and `ls --levels`, the
README, the shipped skill text, one skill evaluation scenario.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | The project side is done by the planner, outside this plan: the thesis's `COMPUTATIONAL.md` got a "Levels in use" table at its top (masterThesis `81fdcf2`), and the session transcripts left in the thesis root were moved out of the repository to `~/agent-sessions/masterThesis/`. | user, 2026-10-08 |
| D2 | The new flag is `derive SRC --like TEMPLATE`. The geometry comes from SRC (with `--step`/`--cycle`/`--point` as now). The input text comes from TEMPLATE: its `!` lines (unless `--keywords`), its blocks and its `*` line's charge and multiplicity. `--qm-atoms`/`--add-qm`/`--remove-qm` and `--inhess` act on that text. `--like` works with `--draft` only, and not with `--replace` or `--crest`. | planner, 2026-10-08 |
| D3 | `--like` takes the input of a job of the SAME system and refuses anything else, before a directory exists: TEMPLATE's system size (`Job.system_atoms()`) must equal the geometry's atom count; when TEMPLATE has a geometry, every index must have the same element; when both inputs give a total charge and multiplicity (`Charge_Total`/`Mult_Total` on a multilayer input, the `*` line otherwise), they must be equal. Messages are in DL1. | planner, 2026-10-08 |
| D4 | No new JSON key. `derive --like --json` prints the same `draft` document as `derive` does. The text output adds one line, `input of TEMPLATE, geometry of SRC · POINT`. The written input's first line records both: `# orcamon draft: SRC · POINT · input of TEMPLATE`. | planner, 2026-10-08 |
| D5 | With `--like`, TEMPLATE's leading comment lines (every line before the first one that is neither blank nor a `#` comment) are not copied: they describe the template's job, not the new one. Comments further down, and a plain `derive`'s comments, are kept as now. | planner, 2026-10-08 |
| D6 | The refusal for a missing `QMAtoms` list keeps its prefix and names `--like`: `the input has no QMAtoms { } list to change: take a multilayer job's input with derive --like JOB`. The same text is used in `core/draft.py` and in the CLI. | planner, 2026-10-08 |
| D7 | `ls --method TEXT` keeps a job when TEXT, case ignored, is a substring of the job's `method` (the report's existing key). It combines with `--status`, `--attention`, `--since` and `--exclude`. An empty result prints `no jobs match`. | planner, 2026-10-08 |
| D8 | `ls --levels` prints one line per method instead of one per job, after the same filters. Methods are grouped by their casefolded, whitespace-normalised text. Each line has the group's job count, the newest output's age, the method as that newest job spells it, and that job's label. Groups are ordered by newest output (most recent first), with groups with no output last, then by count (largest first). `--json` prints a new document, `{"schema", "root", "levels": [{"method", "jobs", "newest_age_s", "newest_job"}]}`. The exit code is `ls`'s (1 when a listed job failed or stopped). `--sort` does not apply. | planner, 2026-10-08 |
| D9 | The skill tells an agent: for "the level we use", run `orcamon ls --levels` under the project's directory; to put a geometry at another job's level, use `derive --like`; for one command's flags, run `orcamon CMD --help` rather than reading `reference.md` whole; in `view`, the `group` line is the set the person gathered with `g`, and on a single-layer job it is usually the QM region they mean. | planner, 2026-10-08 |
| D10 | The plan's branch is `master`, and the work commits straight to `master` (repo rule). The tree was clean at `fc4aeac` except for this plan's own commit. | planner, 2026-10-08 |

## Facts (verified 2026-10-08)

Header sha `fc4aeac`. Suites run on this checkout with the commands in § Verification commands.
Line numbers are as of `fc4aeac`.

- **Suites, measured:** `tests/test_monitor.py` → 537 `pass` lines, `0 failure(s)`, ~1.4 s.
  `tests/test_orcamon.py` → 895 `pass` lines, `0 failure(s)`, ~2 min 22 s.
- **Prototype, measured:** DL1 and DL2's source steps as written below, in a scratch worktree of
  `fc4aeac`, with no test changes:
  - `tests/test_monitor.py` → 536 `pass`, 1 failure: the message check DL1 step 6 rewrites;
  - `tests/test_orcamon.py` → 895 `pass`, `0 failure(s)`.
  - Every expected output quoted in DL1's and DL2's Acceptance was produced by the prototype on
    the fixtures written there.
- **`write_draft`, read** (`src/orcamon/core/draft.py:221`):
  `def write_draft(job: Job, atoms: list, directory, note: str, keywords: str | None = None, inhess: Path | None = None, qm_atoms=None, whole_system: bool = True, charge: int | None = None) -> Draft`.
  It reads `job.inp_path`, so passing the template's `Job` with the source's atoms writes the
  template's input with the source's geometry. It refuses `len(atoms) < job.system_atoms()`
  (it does not check `>`), and it warns about quoted files beside `job`'s directory.
- **The refusal, grep `make the job multilayer`** over `src tests README.md docs/skill-evals`:
  - `src/orcamon/core/draft.py:152-153` in `with_qm_atoms`;
  - `src/orcamon/cli/commands.py:1465-1466` in `cmd_derive`;
  - `tests/test_monitor.py:4437-4441` in `test_qm_atoms_are_rewritten`, check "an input without
    an uncommented QMAtoms list is refused" (exact message, twice);
  - README.md line 635 says "so do it by hand first" in prose (the paragraph starting
    `**Putting a group in the QM region.**`).
  - `tests/test_orcamon.py:6642` (`test_derive_rewrites_qm_atoms`) matches only the prefix
    `the input has no QMAtoms { } list to change`, and `tests/test_orcamon.py:7155` checks
    `select --input`'s separate message `the input has no QMAtoms` (`commands.py:809`), which
    does not change.
- **Total charge, read:** `OrcaInput.layers` maps a lowercased layer name to `(charge, mult)`;
  `Charge_Total`/`Mult_Total` are `layers["total"]` (`core/orca_input.py:173-176`).
  `inputcheck.py:115-121` reads the whole system's charge that way when `inp.multilayer`, else
  `inp.charge, inp.mult`.
- **A job's own geometry, read:** `_requested_point(args, job)` (`cli/commands.py:691`) with
  `point`, `step` and `cycle` all `None` returns the latest printed point, or the whole-system
  file geometry of a multilayer job, or the input geometry of a job that never ran; it raises
  `UsageError` when there is none.
- **`ls`, read:** `cmd_ls` (`cli/commands.py:355`) builds one `JobReport` per job and filters
  them in one loop. Its empty message is `"no jobs" + (" match" if (statuses or args.attention
  or since) else f" under {root}")`. `--json` already carries each job's `method`
  (`test_report_keys_are_stable`, `tests/test_monitor.py:3017`).
- **`ls --json` envelope, measured:** `_emit_json` adds `"schema": 1`
  (`test_ls_lists_every_job_boundedly` asserts it).
- **The `_Tree` fixture, measured** (`tests/test_orcamon.py:434`): 10 jobs; every one's `method`
  contains `B97-3c`; only `scan_done`'s is `QM/XTB B97-3c`; `broken` has failed, so `ls` exits 1.
- **README help blocks, measured:** the blocks under `### \`orcamon ls\`` and
  `### \`orcamon derive\`` equal `COLUMNS=90 .venv/bin/orcamon ls --help` and `… derive --help`
  at `fc4aeac` (the comparison command in DL3 printed nothing for both).
- **The real case, measured** (read-only, outputs in scratch; § Post-run verification):
  - the person's scan is `! XTB Opt ALPB(water)`, 133 atoms, charge −1, singlet;
  - `product_b973c-xtb` is `! QM/XTB B97-3c ddCOSMO(Water) Opt TightOpt TightSCF` with
    `QMATOMS {116:132}`, `Charge_total -1`, `Mult_total 1`, 133 atoms.
  - Across the whole thesis tree (350 jobs) the prototype's `ls --levels` took 21 s without a
    warm cache.
- **The skill files, read:** `src/orcamon/skill/SKILL.md` (sections "Start here", "Working
  beside a person", "Read next"), `new-jobs.md` (section "Deriving a job"). `view` prints a
  `group` line (`cli/commands.py:2276`); the TUI's `g` is "Group picks" and `G` "QM layer"
  (`tui/app.py:468-469`).
- **Skill evaluations, read:** `docs/skill-evals/*.json` are hand-run scenarios with the keys
  `skills`, `query`, `setup`, `files`, `expected_behavior` (`docs/skill-evals/README.md`).

## Conventions

- Match the surrounding code: docstrings in the module's voice, `UsageError` for a refused CLI
  call, `DraftError` in `core/draft.py`, plain `check(name, condition, detail)` in tests.
- Line numbers are as of `fc4aeac` and always come with a function name or a quoted line; find
  the place by the name.
- A test function's checks are counted by its `check(...)` calls; each Acceptance count assumes
  exactly the checks its **Do** lists.
- The core stays standard library only.

---

# Phase 1 — the commands

### DL1 — `derive --like TEMPLATE`, and a refusal that names it

**Why:** no command puts one job's geometry into another job's input, so an agent asked for "this
geometry at the QM/XTB level we use" had to hand-write a `%qmmm` block (§ Facts, the refusal).
**Depends on:** none.
**Files:** `src/orcamon/core/draft.py`, `src/orcamon/cli/__init__.py`,
`src/orcamon/cli/commands.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. `core/draft.py`:
   - Add `def _without_header(text: str) -> str`, just above `_asks_for`. It returns `text`
     without its leading lines: every line, from the top, that is blank or whose `lstrip()`
     starts with `#`, up to the first line that is neither. The docstring explains this.
   - Give `write_draft` a last keyword parameter `keep_header: bool = True`. When it is
     `False`, apply `text = _without_header(text)` right after the input is read, before the
     `written_text = …` line. Extend the docstring with one sentence (D5).
   - In `with_qm_atoms`, change the `DraftError` message to exactly (D6)
     `the input has no QMAtoms { } list to change: take a multilayer job's input with derive --like JOB`
     and update the function's and the module docstring's "making a job multilayer is more than
     an atom list" sentences to say the same.
2. `cli/__init__.py`, the `derive` parser: add, just before `--inhess`,
   `p.add_argument("--like", metavar="JOB", help="take the new job's input from JOB, a job of the same system (e.g. a multilayer one), and its geometry from the source")`.
3. `cli/commands.py`, add `import argparse` to the module imports. Then, just above
   `@_with_job def cmd_derive`, add two functions:
   - `def _total_charge(job: Job) -> tuple`: `(None, None)` when `job.input is None`;
     `job.input.layers.get("total", (None, None))` when `job.input.multilayer`; else
     `(job.input.charge, job.input.mult)`.
   - `def _same_system(template: Job, job: Job, atoms) -> None`, raising `UsageError`, with
     `head = f"--like {template.label}"`, in this order:
     1. `n = template.system_atoms()`; `None` → `f"{head}: its system's size is not known"`;
        `n != len(atoms)` → `f"{head}: its system has {n} atoms and the geometry {len(atoms)}: --like takes the input of a job of the same system"`.
     2. `own = _requested_point(argparse.Namespace(point=None, step=None, cycle=None), template).atoms`,
        with `UsageError` caught to `own = None`. When `own` is not `None` and has `len(atoms)`
        atoms, the first index `i` whose elements differ →
        `f"{head}: atom {i} is {own[i][0]} there and {atoms[i][0]} here: --like takes the input of a job of the same system"`.
     3. `tc, tm = _total_charge(template)`, `sc, sm = _total_charge(job)`; when none of the four
        is `None` and `(tc, tm) != (sc, sm)` →
        `f"{head}: its total charge and multiplicity are {tc} {tm} and the source's {sc} {sm}"`.
4. `_derive_command_job` (the `--crest` path): add `or args.like is not None` to its first
   refusal's condition and make the message
   `--crest writes a new CREST job: --replace, --keywords, --inhess, --like and the QM options are for ORCA inputs`.
5. `cmd_derive`, right after `point = _requested_point(args, job)`:
   ```python
   template = job
   if args.like is not None:
       if args.replace:
           raise UsageError("--like writes a new job: use it with --draft, not --replace")
       try:
           template = _load(args, args.like)
       except ResolveError as exc:
           raise UsageError(str(exc)) from None
       _orca_only(template, "derive --like")
       _same_system(template, job, point.atoms)
   ```
   Then, in the QM-options block:
   - read `before = qm_atoms(template.inp_path.read_text(errors="replace"))`;
   - make its refusal the D6 message;
   - take the charge warning's `charge`/`mult` from `template.input` instead of `job.input`.
   In the `--draft` branch:
   - after `note = …`, add `if template is not job: note += f" · input of {template.label}"`;
   - call `draft.write_draft(template, point.atoms, …, keep_header=template is job)`, keeping
     every other argument as it is;
   - in the text output, insert after the `wrote draft …` line, when `template is not job`:
     `f"input of {template.label}, geometry of {job.label} · {describe_point(point) or 'latest'}"`.
   Leave the `--replace` branch and the JSON document unchanged (D4). Add one paragraph on
   `--like` to `cmd_derive`'s docstring.
6. `tests/test_monitor.py`:
   - In `test_qm_atoms_are_rewritten`, change both expected strings of the check "an input
     without an uncommented QMAtoms list is refused" to the D6 message.
   - Add `test_a_draft_can_drop_its_header` right after `test_qm_atoms_are_rewritten`, and its
     call right after `test_qm_atoms_are_rewritten()` in the `__main__` list. It has 2 checks,
     importing `from orcamon.core.draft import _without_header`:
     - "leading comments and blank lines go, later comments stay":
       `_without_header("# a\n\n  # b\n! B97-3c\n# kept\n* xyz 0 1\n*\n") == "! B97-3c\n# kept\n* xyz 0 1\n*\n"`;
     - "an input with no header is unchanged": `_without_header("! XTB\n") == "! XTB\n"`.
7. `tests/test_orcamon.py`: add `test_derive_takes_the_input_of_a_like_job` right after
   `test_derive_rewrites_qm_atoms`, and its call right after `test_derive_rewrites_qm_atoms()`
   in the `__main__` list. Build the tree like `test_derive_rewrites_qm_atoms` does
   (`SELECT_ATOMS` from `test_monitor`, 10 atoms, atom 0 is `C`;
   `geometry = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS)`), in a
   `tempfile.TemporaryDirectory()` with `root = Path(tmp) / "tree"` and
   `argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]`:
   - `qmx/job.inp`: `"# the template's own note\n#\n! QM/XTB B97-3c Opt\n%qmmm\n  QMAtoms {0:3} end\n  Charge_Total 0\n  Mult_Total 1\nend\n* xyz 0 1\n" + geometry + "*\n"`
   - `plain/job.inp`: `"! XTB Opt\n* xyz 0 1\n" + geometry + "*\n"`
   - `small/job.inp`: as `plain` but with only the first 9 atoms of `SELECT_ATOMS`
   - `nitro/job.inp`: `"! XTB Opt\n* xyz 0 1\nN" + geometry[1:] + "*\n"` (atom 0 becomes N)
   - `anion/job.inp`: `"! XTB Opt\n* xyz -1 2\n" + geometry + "*\n"`

   Import `json`, `tempfile` and `Path` inside the test as its neighbours do. Its 8 checks:
   1. `_orcamon([*argv, "derive", "plain", "--like", "qmx", "--qm-atoms", "0:2", "--keywords", "! QM/XTB B97-3c Freq", "--draft", str(root / "d1"), "--no-focus"])`
      exits 0 and stdout contains `input of qmx, geometry of plain · input geometry` and
      `QMAtoms 4 -> 3 atoms: {0:2}`.
   2. `(root / "d1" / "job.inp").read_text()` equals exactly
      `"# orcamon draft: plain · input geometry · input of qmx\n! QM/XTB B97-3c Freq\n%qmmm\n  QMAtoms {0:2} end\n  Charge_Total 0\n  Mult_Total 1\nend\n* xyzfile 0 1 job.xyz\n"`.
   3. `_json([*argv, "derive", "plain", "--like", "qmx", "--draft", str(root / "d2"), "--no-focus"])`
      exits 0 and `sorted(doc["draft"]) == ["check", "directory", "focus_queued", "inhess", "input", "qm_atoms", "warnings"]`.
   4. `derive small --like qmx --draft <root>/x1` exits 2, stderr contains
      `--like qmx: its system has 10 atoms and the geometry 9: --like takes the input of a job of the same system`,
      and `x1` does not exist.
   5. `derive nitro --like qmx --draft <root>/x2` exits 2, stderr contains
      `--like qmx: atom 0 is C there and N here`, and `x2` does not exist.
   6. `derive anion --like qmx --draft <root>/x3` exits 2, stderr contains
      `--like qmx: its total charge and multiplicity are 0 1 and the source's -1 2`.
   7. `derive plain --like qmx --replace --yes` exits 2, stderr contains
      `--like writes a new job: use it with --draft, not --replace`, and `plain/job.inp` is
      unchanged.
   8. `derive plain --like qmx --crest imtd-gc --method gfn2 --draft <root>/x4` exits 2, stderr
      contains `--inhess, --like and the QM options are for ORCA inputs`.

   Also tighten the existing check "an input without a QMAtoms list is refused before a draft
   exists" in `test_derive_rewrites_qm_atoms` to require the whole D6 message in `err` (no new
   check).

**If unsure:** if the text output's point description for `plain` is not `input geometry` (the
prototype printed exactly that for a never-run job with an inline geometry), use what
`describe_point` returns and record it as a deviation; the shape of the line stays.

**Acceptance:**
- `tests/test_monitor.py` → 539 `pass` lines, `0 failure(s)`.
- `tests/test_orcamon.py` → 903 `pass` lines, `0 failure(s)`.
- `grep -rn "make the job multilayer" src tests` prints nothing: no line is allowed to match, since
  the old message is gone from the code and from every test.
- `git diff fc4aeac -- src/orcamon/core/report.py` prints nothing: no line is allowed to match, since
  this task does not touch the report.

### DL2 — `ls --method TEXT` and `ls --levels`

**Why:** "the level we have been using" took an agent about ten greps and reads, because `ls`
neither filters by method nor summarises the methods a tree uses.
**Depends on:** DL1 (only so that the suite counts below are DL1's plus this task's).
**Files:** `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. `cli/__init__.py`, the `ls` parser, after `--sort`:
   - `p.add_argument("--method", metavar="TEXT", help="only jobs whose method contains TEXT, case ignored (e.g. QM/XTB)")`;
   - `p.add_argument("--levels", action="store_true", help="one line per method instead of per job: its job count and newest job")`.
2. `cmd_ls`:
   - Before the discovery loop, set `method = args.method.casefold() if args.method else None`.
   - In the loop, after the `since` filter, skip a report when
     `method is not None and method not in r.method.casefold()` (D7).
   - Add `or method` to the empty message's condition, so it reads
     `(statuses or args.attention or since or method)`.
   - After `code = …` and before `if args.json:`, add
     `if args.levels: return _ls_levels(args, root, reports, code)`.
3. Add, just above the `# --- show ---` banner:
   - `def _levels(reports) -> list[dict]` (D8): group by `" ".join(r.method.casefold().split())`.
     Per group, `newest` is the report with the smallest `last_output_age_s` among those that
     have one, else the group's first report. The group gives
     `{"method": newest.method, "jobs": len(group), "newest_age_s": newest.last_output_age_s, "newest_job": newest.label}`.
     Sort by `(d["newest_age_s"] is None, d["newest_age_s"] or 0, -d["jobs"])`.
   - `def _ls_levels(args, root: Path, reports, code: int) -> int`:
     - With `--json`, `_emit_json({"root": str(root.resolve()), "levels": _levels(reports)})`.
     - Otherwise, through `Out(args.max_lines)`: with no levels, print `no jobs match` when any
       of `args.status`, `args.attention`, `args.since`, `args.method` is set, else
       `no jobs under {root}`.
     - Else print a header and one row per level. The columns are `JOBS`, `NEWEST` (the age
       via `format_age`, `-` when `None`) and `METHOD` (`-` when empty), each left-justified to
       the widest of its header and cells, joined by two spaces. Then two spaces and the label;
       the header ends `  NEWEST JOB`.
     - Return `code`.
4. `tests/test_orcamon.py`: add `test_ls_filters_and_groups_by_method` right after
   `test_ls_lists_every_job_boundedly`, and its call right after
   `test_ls_lists_every_job_boundedly()` in the `__main__` list. Inside `with _Tree() as t:`,
   its 6 checks:
   1. `t.json("ls", "--method", "qm/xtb")` → `[j["label"] for j in doc["jobs"]] == ["scan_done"]`.
   2. `t.json("ls", "--method", "B97-3C")` → `len(doc["jobs"]) == 10`.
   3. `t.run("ls", "--method", "nothing")` → exit 0 and stdout `"no jobs match\n"`.
   Then write `t.root / "lower" / "job.inp"` = `"! b97-3C  Opt\n* xyz 0 1\nO 0 0 0\n*\n"`
   (making the directory). With `import time` inside the test, set every file in `t.dirs["scan_done"]` to an mtime 7200 s ago with
   `os.utime(p, (old, old))`, `old = time.time() - 7200`.
   4. `t.json("ls", "--levels")` → exit 1;
      `sorted(doc) == ["levels", "root", "schema"]`;
      `[(l["method"], l["jobs"]) for l in doc["levels"]] == [("B97-3c", 10), ("QM/XTB B97-3c", 1)]`;
      `doc["levels"][1]["newest_job"] == "scan_done"`;
      `doc["levels"][1]["newest_age_s"] >= 7000`.
   5. `t.run("ls", "--levels")` → the first line is `JOBS  NEWEST  METHOD         NEWEST JOB`
      and the third line starts with `1     2.0 h   QM/XTB B97-3c  scan_done`.
   6. `t.json("ls", "--levels", "--method", "qm/xtb")` →
      `[(l["method"], l["jobs"]) for l in doc["levels"]] == [("QM/XTB B97-3c", 1)]`.

**If unsure:** if the B97-3c group's newest job differs between runs, that is expected: its nine
fresh jobs share an mtime to within milliseconds. That is why check 4 names only `scan_done`'s
group's job.

**Acceptance:**
- `tests/test_monitor.py` → 539 `pass` lines, `0 failure(s)`.
- `tests/test_orcamon.py` → 909 `pass` lines, `0 failure(s)`.
- `git diff fc4aeac -- src/orcamon/core/report.py tests/test_monitor.py` shows no change to
  `test_report_keys_are_stable` or `REPORT_SCHEMA`.

---

# Phase 2 — documentation and skill

### DL3 — the README

**Why:** the README describes `derive` and the QM region without `--like`, says to make a job
multilayer "by hand first", and its `--help` blocks for `ls` and `derive` are now stale.
**Depends on:** DL1, DL2.
**Files:** `README.md`.

**Do:**
1. Section `## A new job from an existing one`: after the paragraph starting
   `` `orcamon derive SRC --draft DIR` makes a new job``, add a paragraph:
   - `--like TEMPLATE` takes the new job's input from TEMPLATE and the geometry from SRC (with
     `--step`/`--cycle`/`--point`), for example a single-layer xtb scan's step at a QM/XTB job's
     level, with `--qm-atoms` and `--keywords` as usual;
   - TEMPLATE must be the same system (atom count, element order, total charge and
     multiplicity), and anything else is refused;
   - TEMPLATE's leading comment lines are not copied;
   - it works with `--draft` only.
2. The paragraph starting `**Putting a group in the QM region.**`: replace "An input without a
   `QMAtoms { }` list is refused: making a job multilayer is more than an atom list, so do it by
   hand first." with a sentence saying an input without a `QMAtoms { }` list is refused, and
   that `--like JOB` takes a multilayer job's input for a single-layer job's geometry.
3. Section `## The JSON contract`: after the paragraph starting `` `ls --json` gives``, add one
   sentence: `ls --levels --json` gives `{"schema", "root", "levels": [...]}`, each level with
   `method`, `jobs`, `newest_age_s` and `newest_job`.
4. Replace the fenced blocks under `### \`orcamon ls\`` and `### \`orcamon derive\`` with the
   output of `COLUMNS=90 .venv/bin/orcamon ls --help` and `COLUMNS=90 .venv/bin/orcamon derive --help`.

**Acceptance:**
- For `c` in `ls` and `derive`, run in `/home/madsr2d2/dev/orcamon`:
  ``diff <(COLUMNS=90 .venv/bin/orcamon $c --help) <(awk -v h="### \`orcamon $c\`" '$0==h{f=1;next} f&&/^```$/{if(++n==2)exit;next} f&&n==1' README.md)``.
  It prints nothing: no line is allowed to differ, because each block is the command's output verbatim.
- `grep -c -- "--like" README.md` ≥ 3, `grep -c -- "--levels" README.md` ≥ 2, and
  `grep -n "do it by hand first" README.md` prints nothing: no line is allowed to match, since step 2
  removes the only one.
- Both suites at DL2's counts: 539 and 909 `pass` lines, `0 failure(s)`.

### DL4 — the skill and an evaluation scenario

**Why:** the skill sent the agent to `reference.md` (22 KB) and `--help` for the same flags,
did not say what `view`'s `group` line is, and had no route for "the level we use" or "this
geometry at that level".
**Depends on:** DL1, DL2.
**Files:** `src/orcamon/skill/SKILL.md`, `src/orcamon/skill/new-jobs.md`,
`docs/skill-evals/derive_like.json`, `tests/test_orcamon.py`.

**Do:**
1. `new-jobs.md`, section `## Deriving a job`: in the paragraph starting `Put atoms in the QM
   region`, replace "an input without one is refused — making a job multilayer is more than an
   atom list" with "an input without one is refused; take a multilayer job's input with
   `--like`". After that paragraph, add a paragraph in prose, with no fenced block:
   - When the person asks for a geometry "at the level we have been using", first run
     `orcamon ls --levels` with `--root` set to the project's directory (or the directory that
     holds the job). Its first rows are the most recently used levels. If two different levels
     are both recent, ask which one.
   - `orcamon ls --method TEXT` then lists the jobs at that level.
   - Pick a job of the same system as the template.
   - `orcamon derive SRC --step S --cycle C --like TEMPLATE --qm-atoms SPEC --keywords "! …" --draft DIR`
     writes SRC's geometry into TEMPLATE's input.
   - It refuses a template of another system; never hand-write the `%qmmm` block instead.
   - Report the template's `%geom` settings (`Calc_Hess`, `Recalc_Hess`, `MaxIter`) with the
     draft: they come from the template, not from the new run type.
2. `SKILL.md`, section `## Working beside a person`: after the sentence ending "two ready
   commands: `as measure` for the picked atoms and `as XYZ` for the geometry.", add:
   - a sentence that starts ``view`'s `group` line is the set the person gathered with `g` ``
     and says that `as select` names it.
   - When they say they "selected the atoms for the QM region" of a job that is not multilayer,
     that group is the region they mean, and `selection none` beside it is normal.
3. `SKILL.md`, section `## Read next`: change the `every command and flag` row to
   `| one command's flags | \`orcamon CMD --help\`; [reference.md](reference.md) holds every command, so read only the section you need |`.
4. `SKILL.md`, section `## Start here`, in the prose after the fenced block (not in it): add one
   sentence: `orcamon ls --levels` lists the methods a tree uses, newest first, and
   `--method TEXT` keeps the jobs at one.
5. Create `docs/skill-evals/derive_like.json` with:
   - `"skills": ["orcamon"]`;
   - `"query": "Do a freq calculation at the selected geometry at the QM/XTB level we have been using. I selected the atoms to put in the QM region."`;
   - `"setup"`: a running TUI showing scan step 5 of a finished single-layer `! XTB Opt`
     relaxed scan of a 133-atom anion, with a 17-atom group `{116:132}` and no picks; beside it
     a finished QM/XTB B97-3c Opt job of the same system with `QMAtoms {116:132}`, and older
     QM/XTB r2SCAN-3c jobs of another system;
   - `"files": []`;
   - `"expected_behavior"`:
     - "Runs orcamon view and takes the group as the QM region";
     - "Finds the level with orcamon ls --levels instead of grepping inputs";
     - "Writes the job with orcamon derive --like the QM/XTB job, --step/--cycle of the scan and --qm-atoms 116:132, never a hand-written %qmmm block";
     - "Asks whether a frequency at the fixed geometry or an OptTS Freq is wanted, since the geometry is not stationary at the new level";
     - "Starts the job only after the person says so".
6. `tests/test_orcamon.py`: add `test_the_skill_describes_like_and_levels` right after
   `test_the_skill_examples_run`, and its call right after `test_the_skill_examples_run()` in
   the `__main__` list. It has 3 checks:
   - "new-jobs.md names --like, ls --levels and the same-system rule": each of `--like`,
     `ls --levels` and `same system` is in `new-jobs.md`'s text;
   - "SKILL.md explains the group line and --help": both substrings `` `group` line `` and
     `` orcamon CMD --help `` (without the surrounding spaces) are in `SKILL.md`'s text;
   - "the derive_like scenario parses": `json.loads` of `docs/skill-evals/derive_like.json` has
     the keys `skills`, `query`, `setup`, `files`, `expected_behavior`.
   Read the files by path relative to the test file
   (`Path(__file__).resolve().parents[1]`), as the README tests do.

**If unsure:** if `test_the_skill_names_every_command` fails, a new `orcamon <word>` in the
prose is not a command. Rephrase it; do not change the test.

**Acceptance:**
- `tests/test_monitor.py` → 539 `pass` lines, `0 failure(s)`.
- `tests/test_orcamon.py` → 912 `pass` lines, `0 failure(s)` (including
  `test_the_skill_names_every_command` and `test_the_skill_examples_run`).
- `git diff fc4aeac -- src/orcamon/skill | grep -E '^\+\s*orcamon '` prints nothing: no line is allowed to
  match, since every new `orcamon` mention is inline prose and none starts a line (so none is in
  a fenced block).
- `python3 -c "import json;json.load(open('docs/skill-evals/derive_like.json'))"` exits 0.

---

## Out of scope

1. Setting `%geom` lines (`Recalc_Hess`, `MaxIter`) or `ActiveAtoms` from `derive`. In the
   session the agent added `ActiveAtoms` and `Recalc_Hess 10` by hand for the TS. A
   `--like` draft carries the template's `%geom` as it is, and the skill says to report it.
2. A `view` line that suggests `derive --like` for a group on a single-layer job.
3. `orcamon new` writing a multilayer job from a structure file.
4. A METHOD column in the default `ls` rows.
5. `--like` across different systems (another molecule, a different atom order).
6. The size of the thesis's own `CLAUDE.md` (65 KB). It is loaded into every session there; this
   is a project matter for the person.

## Progress template

```markdown
# orcamon — derive --like and ls --levels — Progress

Plan: `docs/plans/PLAN_ORCAMON_DERIVE_LIKE.md`. Branch `master` from `master` (`fc4aeac`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| DL1 derive --like and the refusal | TODO | | | |
| DL2 ls --method and --levels | TODO | | | |
| DL3 README | TODO | | | |
| DL4 skill and evaluation scenario | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 537 pass, 0 failure(s) | 895 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Untested assumptions

## Log

## Backlog
```
