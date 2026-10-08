# orcamon — fixes after the derive --like run (DF1–DF2)

**Written:** 2026-10-08. **Verified against:** `master` at `9a26684` (both suites run; the JSON
schema values measured on a synthetic tree; every grep below run).
**Branch:** `master` (this repo commits straight to `master`).
**Progress file:** `docs/plans/PLAN_ORCAMON_DERIVE_LIKE_FIXES_PROGRESS.md` (template at the end).

The review of the `PLAN_ORCAMON_DERIVE_LIKE.md` run (2026-10-08) left two items for a next plan:
- **The README misstates the JSON schema.** It says every `--json` document is
  `{"schema": 2, ...}`. The outer document's `schema` is 1 (`SCHEMA` in `cli/commands.py`),
  and the report inside it carries its own `schema`, 4 (`REPORT_SCHEMA`). The `2` dates from
  commit `3d4e836` (2026-10-04), which bumped the report to schema 2 and wrote that number into
  the sentence about the outer document. A test pins the wrong string.
- **`ls --levels`'s help does not say that it ignores `--sort`.** Its rows are always newest
  first (decision D8 of that plan).

**The goal a deviation must still meet:**
- the README states both schema numbers correctly;
- a test reads both numbers from the code, so the README cannot drift again;
- no code behaviour changes apart from one help string.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer, core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_df/xdg XDG_STATE_HOME=/tmp/orcamon_df/state XDG_CONFIG_HOME=/tmp/orcamon_df/config .venv/bin/python tests/test_monitor.py` | 539 `pass` lines, last line `0 failure(s)` | ~2 s |
| CLI, TUI, skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_df/xdg XDG_STATE_HOME=/tmp/orcamon_df/state XDG_CONFIG_HOME=/tmp/orcamon_df/config .venv/bin/python tests/test_orcamon.py` | 912 `pass` lines, last line `0 failure(s)` | ~2 min 25 s; give the bash call a timeout of at least 300000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_df/xdg /tmp/orcamon_df/state
/tmp/orcamon_df/config`. Count `pass` lines by piping a command's output into
`grep -c '^  pass'`. Every task runs both commands. Each task's Acceptance gives the counts it
must end at.

Every test builds a synthetic tree in a temporary directory and reads no real job. A new test
function runs only if it is added to the explicit list in the `if __name__ == "__main__":`
block at the bottom of its file.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a suite count (`pass` lines or `0 failure(s)`) differs from the task's Acceptance;
- `SCHEMA` in `cli/commands.py` is not 1 or `REPORT_SCHEMA` in `core/report.py` is not 4 on
  the checkout;
- a test outside the ones a task's **Do** names would have to change.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never change `SCHEMA`, `REPORT_SCHEMA` or any `--json` key set. This plan corrects the
  documentation, not the documents.
- Never read, write or run anything in the person's real job directories; never start, stop or
  signal ORCA, xtb or CREST.
- Never define the same top-level name in both `tests/test_monitor.py` and
  `tests/test_orcamon.py`, and never add a new root `test_*.py` file.
- Never edit anything outside `/home/madsr2d2/dev/orcamon`.
- Never push.

## Scope

**In scope:** the README's `## The JSON contract` section, the test that pins its schema
number, `ls --levels`'s help string and the README's `ls` help block.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | The README names two schemas: the outer document's (`{"schema": 1, ...}`, the same for every command) and the report's own (`schema` inside `show`'s `"job"` and each of `ls`'s `"jobs"`, currently 4). The existing history sentences ("schema 2 added …, schema 3 added …, schema 4 added …") describe the report's schema and stay. | planner, 2026-10-08 |
| D2 | The README check moves out of `test_the_docs_name_xtb_and_crest` into a new test. That test builds both expected strings from `SCHEMA` and `REPORT_SCHEMA`, so a future bump without a README edit fails. | planner, 2026-10-08 |
| D3 | `ls --sort` keeps its help. `--levels`'s help says its rows are newest first and that `--sort` does not apply. The behaviour does not change. | planner, 2026-10-08 |
| D4 | The plan's branch is `master`; the tree was clean at `9a26684` before this plan's own commit. | planner, 2026-10-08 |

## Facts (verified 2026-10-08)

Header sha `9a26684`. Line numbers are as of that commit and come with a quoted line.

- **Suites, measured:** `tests/test_monitor.py` → 539 `pass` lines, `0 failure(s)`, ~1.4 s.
  `tests/test_orcamon.py` → 912 `pass` lines, `0 failure(s)`, ~2 min 25 s.
- **The two schemas, read and measured:**
  - `src/orcamon/cli/commands.py:42` `SCHEMA = 1`, used by `_emit_json` (`commands.py:90`) as
    the outer document's `schema`, unchanged since `776092b` (2026-09-28).
  - `src/orcamon/core/report.py:28` `REPORT_SCHEMA = 4`, the report's own `schema` key.
  - On a one-job synthetic tree, `show --json` printed outer `schema` 1 and `job.schema` 4, and
    `ls --json` printed outer `schema` 1 and `jobs[0].schema` 4.
- **The wrong number, grep `"schema": 2`** over `README.md`, `src`, `tests`:
  - `README.md:98` "Every command's `--json` prints one document, `{"schema": 2, ...}`, and";
  - `tests/test_orcamon.py`, `test_the_docs_name_xtb_and_crest` (line 9656), the check "the
    README has an xtb and CREST section, the no_log flag and schema 2", whose condition ends
    `and '"schema": 2' in readme`.
  - There are no other matches. The skill (`src/orcamon/skill/SKILL.md:52`) mentions "a `schema`
    key" with no number, and stays.
- **The README paragraph on `ls --json`, read** (`README.md:115`): it starts
  "`ls --json` gives `{"schema", "root", "jobs": [...]}`, the same keys" and goes on "without
  `crash_lines` and `criteria`. Changing the key set bumps `schema`; schema 2 added …".
- **`--levels`'s help, grep `one line per method`:**
  - `src/orcamon/cli/__init__.py:122` (the `ls` parser) and the README's `ls` help block
    (`README.md:1056`);
  - no test matches the string.
- **README help blocks, measured:** the block under `` ### `orcamon ls` `` equals
  `COLUMNS=90 .venv/bin/orcamon ls --help` at `9a26684` (DL3's comparison command prints
  nothing).

## Conventions

- README prose: one sentence per idea, backticks for keys and code, wrapped near 75 columns
  like its neighbours.
- Tests: plain `check(name, condition, detail)`; README tests read the file by path from
  `Path(__file__).resolve().parents[1]`, as `test_the_docs_name_xtb_and_crest` does.

---

# Phase 1 — documentation

### DF1 — the README states both JSON schemas, and a test holds it to the code

**Why:** `README.md:98` gives the outer document's schema as 2. It is 1, and the report's own
schema is 4 (§ Facts). A test pins the wrong number.
**Depends on:** none.
**Files:** `README.md`, `tests/test_orcamon.py`.

**Do:**
1. `README.md`, section `## The JSON contract`, first paragraph:
   - Replace `` `{"schema": 2, ...}` `` with `` `{"schema": 1, ...}` ``.
   - After the sentence "…and nothing else on stdout.", add the sentence
     "That outer `schema` is the same for every command."
2. Same section, the paragraph starting "`ls --json` gives": replace
   "Changing the key set bumps `schema`;" with
   "The report has its own `schema`, currently 4, and changing the report's key set bumps it;".
   The rest of the paragraph ("schema 2 added …" through "schema 4 added …") stays as it is.
3. `tests/test_orcamon.py`, `test_the_docs_name_xtb_and_crest`:
   - Remove `and '"schema": 2' in readme` from the first check's condition.
   - Rename that check to "the README has an xtb and CREST section and the no_log flag".
   - Make its detail "the section or the flag is missing". The check count does not change.
4. `tests/test_orcamon.py`: add `test_the_readme_states_both_schemas` right after
   `test_the_docs_name_xtb_and_crest`, and its call right after
   `test_the_docs_name_xtb_and_crest()` in the `__main__` list. It imports
   `from orcamon.cli.commands import SCHEMA` and
   `from orcamon.core.report import REPORT_SCHEMA`, reads the README as its neighbour does, and
   has 2 checks:
   - "the README gives the outer document's schema":
     `f'{{"schema": {SCHEMA}, ...}}' in readme`;
   - "the README gives the report's own schema":
     `` f"The report has its own `schema`, currently {REPORT_SCHEMA}" in readme ``.

   The README text may wrap that second sentence across lines; if it does, compare against
   `" ".join(readme.split())` instead of `readme` in that check, and say so in the check's
   detail.

**If unsure:** if the wrapped README splits `{"schema": 1, ...}` across two lines, rewrap the
paragraph so the literal stays on one line. Do not loosen the check.

**Acceptance:**
- `grep -c '"schema": 2' README.md` prints `0`, and `grep -c '{"schema": 1, ...}' README.md`
  prints `1`.
- `tests/test_monitor.py` → 539 `pass` lines, `0 failure(s)`.
- `tests/test_orcamon.py` → 914 `pass` lines, `0 failure(s)`.
- A temporary edit of `README.md` back to `{"schema": 2, ...}` makes
  `test_the_readme_states_both_schemas` fail. Run the suite once with that edit, then undo it
  with `git checkout README.md` before committing. Record the failing line in the progress
  note.

### DF2 — `ls --levels`'s help says how its rows are ordered

**Why:** `--levels` always orders its rows newest first and ignores `--sort` (D3), but its help
does not say so.
**Depends on:** DF1 (only so that the suite counts below include DF1's).
**Files:** `src/orcamon/cli/__init__.py`, `README.md`.

**Do:**
1. `src/orcamon/cli/__init__.py`, the `ls` parser's `--levels` argument: make its help exactly
   `one line per method instead of per job, newest first: its job count and newest job (--sort does not apply)`.
2. Replace the fenced block under `` ### `orcamon ls` `` in `README.md` with the output of
   `COLUMNS=90 .venv/bin/orcamon ls --help`.

**Acceptance:**
- In `/home/madsr2d2/dev/orcamon`,
  ``diff <(COLUMNS=90 .venv/bin/orcamon ls --help) <(awk -v h="### \`orcamon ls\`" '$0==h{f=1;next} f&&/^```$/{if(++n==2)exit;next} f&&n==1' README.md)``
  prints nothing: no line is allowed to differ, because the block is the command's output
  verbatim.
- `COLUMNS=200 .venv/bin/orcamon ls --help | grep -c -- "--sort does not apply"` prints `1`
  (wide enough that argparse does not wrap the help line).
- `tests/test_monitor.py` → 539 `pass` lines, `0 failure(s)`.
- `tests/test_orcamon.py` → 914 `pass` lines, `0 failure(s)`.

---

## Out of scope

1. The cosmetic reflows the last run left in `README.md` and `SKILL.md`, and the inline code span
   that wraps across a line in `new-jobs.md` (the review sorted these as "drop").
2. The unused `import json` in `test_derive_takes_the_input_of_a_like_job` (dropped as well).
3. Letting `--levels` honour `--sort`.
4. Everything the previous plan left out of scope: `%geom`/`ActiveAtoms` from `derive`, a
   `view` suggestion of `derive --like`, multilayer `orcamon new`, a default METHOD column in
   `ls`, `--like` across systems.

## Progress template

```markdown
# orcamon — fixes after the derive --like run — Progress

Plan: `docs/plans/PLAN_ORCAMON_DERIVE_LIKE_FIXES.md`. Branch `master` from `master` (`9a26684`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| DF1 README states both schemas | TODO | | | |
| DF2 --levels help names its order | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 539 pass, 0 failure(s) | 912 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Untested assumptions

## Log

## Backlog
```
