# orcamon — README JSON-contract rewrap (RW1)

**Written:** 2026-10-08. **Verified against:** `master` at `a39b9d6` (the README paragraph and the
schema test read; the two suite counts carried from the `PLAN_ORCAMON_DERIVE_LIKE_FIXES` run of
2026-10-08).
**Branch:** `master` (this repo commits straight to `master`).
**Progress file:** `docs/plans/PLAN_ORCAMON_README_WRAP_PROGRESS.md` (template at the end).

The review of the `PLAN_ORCAMON_DERIVE_LIKE_FIXES` run left one cosmetic item in its backlog: the
`## The JSON contract` paragraph in `README.md` has an uneven line break (`README.md:117` is
short) because the sentence `The report has its own \`schema\`, currently 4` is kept on one
source line for `test_the_readme_states_both_schemas`, which matches the raw README text. This
plan replaces that paragraph with an evenly wrapped text and makes the test compare on words, not
line breaks, so wrapping is free.

**The goal a deviation must still meet:**
- the README's `## The JSON contract` paragraph reads as one evenly wrapped paragraph, and no
  tested sentence is forced onto its own source line;
- `test_the_readme_states_both_schemas` still fails if either schema number in the README is
  wrong, and now ignores where the README wraps;
- no code behaviour changes: only README prose and one test's comparison change.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated
here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer, core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_rw/xdg XDG_STATE_HOME=/tmp/orcamon_rw/state XDG_CONFIG_HOME=/tmp/orcamon_rw/config .venv/bin/python tests/test_monitor.py` | 539 `pass` lines, last line `0 failure(s)` | ~2 s |
| CLI, TUI, skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_rw/xdg XDG_STATE_HOME=/tmp/orcamon_rw/state XDG_CONFIG_HOME=/tmp/orcamon_rw/config .venv/bin/python tests/test_orcamon.py` | 914 `pass` lines, last line `0 failure(s)` | ~2 min 25 s; give the bash call a timeout of at least 300000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_rw/xdg /tmp/orcamon_rw/state
/tmp/orcamon_rw/config`. Count `pass` lines by piping a command's output into
`grep -c '^  pass'`. Every task runs both commands. The task's Acceptance gives the counts it
must end at.

Every test builds a synthetic tree in a temporary directory and reads no real job. A new test
function runs only if it is added to the explicit list in the `if __name__ == "__main__":`
block at the bottom of its file; RW1 adds no test, so that list is untouched.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a suite count (`pass` lines or `0 failure(s)`) differs from the task's Acceptance;
- `SCHEMA` in `src/orcamon/cli/commands.py` is not 1 or `REPORT_SCHEMA` in
  `src/orcamon/core/report.py` is not 4 on the checkout;
- the exact README replacement text in RW1 does not fit the paragraph's width, or a step would
  need a wrap decision the plan did not make (D3);
- a test outside `test_the_readme_states_both_schemas` would have to change.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never change `SCHEMA`, `REPORT_SCHEMA` or any `--json` key set. This plan corrects prose and
  one test comparison, not the documents.
- Never edit `docs/plans/PLAN_ORCAMON_DERIVE_LIKE_FIXES.md` or its progress file; D1 leaves that
  archived plan as written.
- Never read, write or run anything in the person's real job directories; never start, stop or
  signal ORCA, xtb or CREST.
- Never define the same top-level name in both `tests/test_monitor.py` and
  `tests/test_orcamon.py`, and never add a new root `test_*.py` file.
- Never edit anything outside `/home/madsr2d2/dev/orcamon`.
- Never push.

## Scope

**In scope:** the `## The JSON contract` paragraph in `README.md` (currently lines 116–124) and
the comparison in `test_the_readme_states_both_schemas` (`tests/test_orcamon.py`).
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | The follow-up fixes only the README rewrap and the schema test's wrapping-sensitivity. The stale `912` in the archived `PLAN_ORCAMON_DERIVE_LIKE_FIXES.md` verification table is dropped, not corrected (it was the true baseline at `9a26684`, and that plan is a record). | user, 2026-10-08 |
| D2 | `test_the_readme_states_both_schemas` compares against `" ".join(readme.split())` (whitespace-normalized) instead of raw `readme`, for both checks. This is the fallback DF1's plan sanctioned; it does not weaken the check, because every other character is compared exactly. | planner, 2026-10-08 |
| D3 | The replacement paragraph is wrapped at no more than 75 columns, matching the README's prose. The exact text is given in RW1, so no wrap choice is left to the implementer. | planner, 2026-10-08 |
| D4 | The plan's branch is `master`; the tree was clean at `a39b9d6` before this plan's own commit. | planner, 2026-10-08 |

## Facts (verified 2026-10-08)

Header sha `a39b9d6`. Line numbers are as of that commit and come with a quoted line.

- **Suites, measured** (in the `PLAN_ORCAMON_DERIVE_LIKE_FIXES` run, 2026-10-08):
  `tests/test_monitor.py` → 539 `pass` lines, `0 failure(s)`, ~1.4 s.
  `tests/test_orcamon.py` → 914 `pass` lines, `0 failure(s)`, ~2 min 25 s. The planner session's
  shell is restricted to `ls`/`git`, so it re-read the files below but did not re-run the suites;
  the implementer and reviewer both run them.
- **The paragraph, read** (`README.md:116–124`):
  - `README.md:116` `` `ls --json` gives `{"schema", "root", "jobs": [...]}`, the same keys ``
  - `README.md:117` `` without `crash_lines` and `criteria`. `` — short; the next sentence
    starts a new source line at 118. This is the uneven break the review flagged.
  - `README.md:118` `` The report has its own `schema`, currently 4, and changing the report's ``,
    through `README.md:124` `ORCA printed that the numerical frequency calculation is not
    complete.`
- **The test, read** (`tests/test_orcamon.py:9671–9684`): `test_the_readme_states_both_schemas`
  reads the README by path and checks the raw text: line 9680 is
  `f'{{"schema": {SCHEMA}, ...}}' in readme` and line 9683 is
  `` f"The report has its own `schema`, currently {REPORT_SCHEMA}" in readme ``. Its call is in
  the `__main__` list at line 11804; RW1 adds no test, so that list does not change. The test
  has 2 checks, and 914 is the current total.
- **The two constants, read:** `SCHEMA = 1` (`src/orcamon/cli/commands.py:42`); `REPORT_SCHEMA =
  4` (`src/orcamon/core/report.py:28`).
- **Other README readers, grep `README.md` in `tests/test_orcamon.py`:** the tests at lines
  9662, 9693, 9713, 9731, 9749, 9760, 9773 and 11634. Each checks substrings with `in readme`;
  none compares a README `--help` block to command output (grep `--help`/`COLUMNS` over the
  tests found only environment settings and skill-string checks). The only token from the
  reflowed paragraph that a substring test names is `"schema 4"`
  (`test_the_docs_name_the_job_workflow`, `tests/test_orcamon.py:9734`); the RW1 text keeps
  `schema 4` contiguous.
- **Grep for the paragraph's old literals:** `The report has its own` appears only at
  `README.md:118` and `tests/test_orcamon.py:9683` (and in the two plan files as prose).
  `` `ls --json` gives `` appears only at `README.md:116` outside plan files.

## Conventions

- README prose: one sentence per idea, backticks for keys and code, wrapped near 75 columns like
  its neighbours (`README.md:98–114`).
- Tests: plain `check(name, condition, detail)`; README tests read the file by path from
  `Path(__file__).resolve().parents[1]`, as the function's neighbours do.
- Line numbers are as of the base commit `a39b9d6` and are given beside a quoted line.

---

# Phase 1 — documentation

### RW1 — the README JSON-contract paragraph reflows and the schema test ignores wrapping

**Why:** `README.md:117` is a short line because the tested sentence
`The report has its own \`schema\`, currently 4` is kept on one source line for
`tests/test_orcamon.py:9683`, which matches the raw README text (§ Facts). The paragraph reads
unevenly as a result. Making the test whitespace-insensitive frees the paragraph to reflow.
**Depends on:** none.
**Network:** none.
**Files:** `README.md`, `tests/test_orcamon.py`.

**Do:**
1. `tests/test_orcamon.py`, `test_the_readme_states_both_schemas` (the `readme = ...` line and
   the two `check(...)` calls, currently lines 9678–9684): immediately after the
   `readme = (Path(...) / "README.md").read_text(encoding="utf-8")` line, add
   `flat = " ".join(readme.split())`. Change the first check's condition from
   `f'{{"schema": {SCHEMA}, ...}}' in readme` to `f'{{"schema": {SCHEMA}, ...}}' in flat`, and
   the second check's condition from
   `` f"The report has its own `schema`, currently {REPORT_SCHEMA}" in readme `` to the same
   string `in flat`. Change nothing else: keep both check names and both detail strings, and the
   first check uses `flat` too, so a future reflow of `README.md:98` cannot break it either.
2. `README.md`, replace the nine existing lines 116–124 (the paragraph from
   `` `ls --json` gives `` through
   `ORCA printed that the numerical frequency calculation is not complete.`) with exactly these
   nine lines, verbatim:

```text
`ls --json` gives `{"schema", "root", "jobs": [...]}`, the same keys
without `crash_lines` and `criteria`. The report has its own `schema`,
currently 4, and changing the report's key set bumps it; schema 2 added
`program` (`"orca"`, `"xtb"` or `"crest"`) and `conformers` (a CREST run's
final unique conformer count, else `null`). schema 3 added
`hessian_done` and `hessian_total`: a numerical Hessian's
displaced-geometry gradients started and its total, both `null` when no
such Hessian is running. schema 4 added `hessian_incomplete`, true when
ORCA printed that the numerical frequency calculation is not complete.
```

**If unsure:** the text above is the only correct wrapping; do not re-wrap it by hand. If any of
its lines exceeds 75 columns in the editor, stop and report NEEDS_USER rather than choosing a
different wrap.

**Acceptance:**
- In `/home/madsr2d2/dev/orcamon`, the paragraph has no line over 75 columns and, except its
  last line, none under 55. On success this awk prints nothing; other than the two failure
  strings `too long <n>` and `too short <n>` (one per offending line), no output is allowed, so
  any output at all is a failure:
  ``awk -v s='`ls --json` gives' -v e='ORCA printed that the numerical frequency calculation is not complete.' '$0==s{f=1} f{if(length>75)print "too long " length; if($0!=e&&length<55)print "too short " length} $0==e{exit}' README.md``
- `grep -c 'in flat' tests/test_orcamon.py` prints `2`, both inside
  `test_the_readme_states_both_schemas`, and `grep -c 'flat = " ".join(readme.split())'
  tests/test_orcamon.py` prints `1` (`grep -n` to show the line).
- Temporary experiment: change `README.md`'s `currently 4` to `currently 5`, run
  `tests/test_orcamon.py` once and see
  `FAIL  the README gives the report's own schema: the report's schema is missing or stale`,
  then change it back to `currently 4` by the same edit. Do **not** run `git checkout README.md`,
  which would discard the uncommitted rewrap. Record the failing line in the progress note.
- `tests/test_monitor.py` → 539 `pass` lines, last line `0 failure(s)`.
- `tests/test_orcamon.py` → 914 `pass` lines, last line `0 failure(s)`.

---

## Out of scope

1. The stale `912` in `PLAN_ORCAMON_DERIVE_LIKE_FIXES.md:32` (D1: dropped, not corrected).
2. The unused `import json` in `test_derive_takes_the_input_of_a_like_job`.
3. Letting `ls --levels` honour `--sort`.
4. Everything the earlier plans left out of scope: `%geom`/`ActiveAtoms` from `derive`, a `view`
   suggestion of `derive --like`, multilayer `orcamon new`, a default METHOD column in `ls`,
   `--like` across systems.

## Progress template

```markdown
# orcamon — README JSON-contract rewrap — Progress

Plan: `docs/plans/PLAN_ORCAMON_README_WRAP.md`. Branch `master` from `master` (`a39b9d6`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RW1 README rewrap and wrapping-insensitive test | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 539 pass, 0 failure(s) | 914 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Untested assumptions

## Log

## Backlog
```
