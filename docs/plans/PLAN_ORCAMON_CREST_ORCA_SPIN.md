# orcamon — closed-shell ORCA levels only, and a missing orca_cmd is an error (CS1–CS2)

**Written:** 2026-10-07. **Verified against:** `master` at `f9e1288` (both suites run; code read; the installed CREST run in scratch with a stand-in ORCA and a guard on `PATH`).
**Branch:** `master` (this repo commits straight to master).
**Progress file:** `docs/plans/PLAN_ORCAMON_CREST_ORCA_SPIN_PROGRESS.md` (template at the end).

For a CREST level that calls ORCA, the installed CREST passes the level's `uhf` to ORCA as the
**multiplicity**, not as the number of unpaired electrons (§ Facts). orcamon writes
`uhf = mult - 1`, so every open-shell ORCA level orcamon writes or accepts runs with the wrong
spin: a doublet as a singlet, a triplet as a doublet. Closed-shell levels are right. This plan
makes `derive --method orca` refuse an open-shell job and `check` refuse an open-shell ORCA level,
and turns the missing-`orca_cmd` warning into an error, because that CREST then cannot start
ORCA at all. **The goal a deviation must still meet:** no ORCA level orcamon writes or passes in
`check` reaches ORCA with a multiplicity other than the one the person asked for; GFN levels are
unchanged; no `--json` key set or `REPORT_SCHEMA` changes; no test starts ORCA or CREST.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop
itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer, core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_cs/xdg XDG_STATE_HOME=/tmp/orcamon_cs/state XDG_CONFIG_HOME=/tmp/orcamon_cs/config .venv/bin/python tests/test_monitor.py` | 527 `pass` lines, last line `0 failure(s)` | ~2 s |
| CLI, TUI, skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_cs/xdg XDG_STATE_HOME=/tmp/orcamon_cs/state XDG_CONFIG_HOME=/tmp/orcamon_cs/config .venv/bin/python tests/test_orcamon.py` | 871 `pass` lines, last line `0 failure(s)` | ~140 s; give the bash call a timeout of at least 300000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_cs/xdg /tmp/orcamon_cs/state
/tmp/orcamon_cs/config`. Count `pass` lines by piping a command's output into
`grep -c '^  pass'`. Every task runs both commands; test_monitor.py stays at 527.

### Smoke checks

| What it shows | After task | Command (scratch only) | Expected | Time | Who |
|---|---|---|---|---|---|
| a closed-shell ORCA level reaches ORCA as multiplicity 1, and an open-shell derive is refused, with no real ORCA reachable | CS1 | the block below | `*xyz 0 1  # charge and multiplicity (2S+1)`, then `open-shell derive exit 2`, then `guard not called` | ~5 s | reviewer |

```bash
T=$(mktemp -d) && R=/home/madsr2d2/dev/orcamon && mkdir -p "$T/guard" "$T/bin" "$T/x" "$T/s" "$T/c" \
 && for n in orca orc; do printf '#!/bin/sh\necho "%s $*" >> "%s/guard.log"; exit 97\n' "$n" "$T" > "$T/guard/$n"; chmod +x "$T/guard/$n"; done \
 && printf '#!/bin/sh\ncp ORCA.in "%s/ORCA.in.seen"; exit 1\n' "$T" > "$T/bin/orca" && chmod +x "$T/bin/orca" \
 && for i in 0 1 2 3 4 5 6 7 8 9; do : > "$T/bin/orca_$i"; done \
 && export PATH="$T/guard:$PATH" HERDR_ENV=0 XDG_CACHE_HOME="$T/x" XDG_STATE_HOME="$T/s" XDG_CONFIG_HOME="$T/c" \
 && printf '3\nwater\nO 0.000 0.000 0.120\nH 0.000 0.780 -0.470\nH 0.000 -0.780 -0.470\n' > "$T/w.xyz" \
 && $R/.venv/bin/orcamon --root "$T" new "$T/w.xyz" --charge 0 --mult 1 --draft "$T/src" --no-focus > /dev/null \
 && $R/.venv/bin/orcamon --root "$T" derive src --crest ancopt --method orca --orca-cmd "$T/bin/orca" --orca-input "! r2scan-3c" --threads 1 --draft "$T/o1" --no-focus > /dev/null \
 && (cd "$T/o1" && timeout 60 /home/madsr2d2/crest-3.0.2/crest job.toml > job.out 2>&1); \
 grep '^\*xyz' "$T/ORCA.in.seen"; \
 $R/.venv/bin/orcamon --root "$T" derive src --crest ancopt --method orca --orca-cmd "$T/bin/orca" --orca-input "! r2scan-3c" --mult 3 --threads 1 --draft "$T/o3" --no-focus > "$T/o3.txt" 2>&1; echo "open-shell derive exit $?"; \
 cat "$T/guard.log" 2>/dev/null || echo "guard not called"
```

The stand-in `orca` only saves the input CREST hands it (CREST then reports a failed
optimization, which is expected). The guard directory comes first on `PATH` and holds `orca`
and `orc` scripts that log and exit 97, so no fallback can reach the real ORCA. At base this
block prints `*xyz 0 1 …`, `open-shell derive exit 0` (the bug) and `guard not called`
(*measured*, § Facts).

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a task would change an existing `--json` key set or `REPORT_SCHEMA`;
- a suite count differs from the task's Acceptance;
- a test other than the ones a task's **Do** names would have to change;
- the smoke check prints anything other than its Expected lines, or the guard is called;
- a fact in § Facts is wrong in a way that changes a task's design.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never start ORCA or CREST from a test; only the stand-in `crest` from `_fake_program` runs, in
  `test_run_and_stop_an_xtb_or_crest_job`. `_fake_orca` is a path, never executed.
- Never run anything that could reach the real ORCA (`/home/madsr2d2/orca_6_1_1/orca`, on
  `PATH`): the smoke check's guard comes first on `PATH`, and every ORCA level names a stand-in.
- Never change GFN levels' `uhf` handling: for them CREST reads `uhf` as unpaired electrons.
- Never change `REPORT_SCHEMA`, `orcamon show`'s lines, or any `--json` key set.
- Never put a project's paths, job names or chemistry into the package or the shipped skill.
- Never add an `orcamon …` line inside a fenced block in the skill.
- Never add a non-standard-library import to `orcamon.core` or `orcamon.cli`.

## Scope

**In scope:** the open-shell refusal in `derive --method orca` and in `check`; the
missing-`orca_cmd` error; README and skill sentences; the tests for them.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | Refuse open-shell ORCA levels: `derive --method orca` refuses a multiplicity other than 1, and `check` reports an ORCA level whose `uhf` is not 0, or that has a `multiplicity` key, as an error. No `multiplicity = M` workaround: CREST maps `uhf` and `multiplicity` to the same field, so the workaround would silently give M+1 once CREST passes that field correctly. | user, 2026-10-07 |
| D2 | A missing `orca_cmd` on an ORCA level is an error (`crest_orca_cmd`), not a warning: the installed CREST then calls `orc` and never starts ORCA (§ Facts). | planner, 2026-10-07 |
| D3 | GFN levels keep `uhf = mult - 1` and today's parity check; nothing outside an ORCA level changes. | planner, 2026-10-07 |
| D4 | Run this plan before `PLAN_ORCAMON_GEOMETRY_SOURCES.md` (GS1–GS4, committed at `f9e1288`, not yet run). Both touch `src/orcamon/cli/commands.py` and `tests/test_orcamon.py`; this plan's counts are measured at `f9e1288`. If GS runs first, re-measure the suites and update the counts before this one runs. | planner (recommended; person to confirm), 2026-10-07 |
| D5 | Workspace: the tree is clean at `f9e1288`; the plan is committed on `master` by itself before the run. | planner, 2026-10-07 |

## Facts (verified 2026-10-07)

### Environment

- `/home/madsr2d2/dev/orcamon/.venv/bin/python` is Python 3.12.3. Base `f9e1288`. *measured*.
- Suites at `f9e1288`: test_monitor.py 527 `pass` / `0 failure(s)` (2 s); test_orcamon.py 871
  `pass` / `0 failure(s)` (137 s). *measured*.
- `git status --porcelain` at `f9e1288` is empty. *measured*.

### The installed CREST (`/home/madsr2d2/crest-3.0.2/crest`, 3.0.2, commit `cfdc301`)

- **Spin.** For an ORCA level, CREST writes `*xyz <chrg> <uhf>` into `ORCA.in`, raising a `uhf`
  below 1 to 1. *read*: `src/calculator/orca_sc.f90:158-159` at `cfdc301` and at `v3.0.2`
  (`if(calc%uhf < 1) calc%uhf = 1 !> ORCA uses multiplicity, not n_alpha - n_beta!`).
  *measured* with a stand-in ORCA, `chrg = 1`: `uhf = 0` → `*xyz 1 1`; `uhf = 1` → `*xyz 1 1`;
  `multiplicity = 2` → `*xyz 1 2` (the log prints `UHF parameter : 2`, so `multiplicity` sets
  the same field as `uhf`).
- **No `orca_cmd`.** CREST prints `**WARNING** ORCA cmd line not specified, falling back to
  'orca'`, then calls `orc ORCA.in` (the fallback name is declared three characters long), which
  is not ORCA; the run fails (exit 155, `TOTAL ENERGY 0.0`). *measured*, with guard scripts
  `orca` and `orc` first on `PATH`: the guard log shows `orc called: ORCA.in` twice.
- **The smoke check at base** prints `*xyz 0 1  # charge and multiplicity (2S+1)`,
  `open-shell derive exit 0` and `guard not called`. *measured*.

### Code at `f9e1288` (line numbers as of this commit; find the code by the name beside them)

- `src/orcamon/core/cresttoml.py`, `check_crest_job`: the ORCA-level loop starts at
  `for level in tables:` / `if not is_orca_level(level): continue` (438-440); its first block
  (441-449) appends the `crest_orca_cmd` **warning** `"no orca_cmd: CREST runs \`orca\` from
  PATH, and ORCA needs its full path to run in parallel"` when `orca_cmd` is None, and an error
  when it is not a non-empty string. `write_crest_job` writes `uhf = {mult - 1}` (351) for every
  level; `toml_input` and the parity check read `uhf` (294-300, 508-517).
- `src/orcamon/cli/commands.py`, `_derive_command_job`: the ORCA block ends with
  `orca_template = cresttoml.orca_template_text(args.orca_input)` (1313); `mult` is known after
  `mult = args.mult if args.mult is not None else (...)` and the
  `if charge is None or mult is None:` refusal (1317-1321).
- Every place the change touches (*measured*: `grep -rn "crest_orca_cmd\|uhf = \|--mult" src tests README.md src/orcamon/skill docs/skill-evals`):
  - `crest_orca_cmd`: only `cresttoml.py:444, 448` and the test check
    `"an ORCA level with no orca_cmd exits 0 with a warning"` (`tests/test_orcamon.py:10155`,
    in `test_check_reads_a_crest_toml`, case `orca_nocmd`).
  - `uhf = ` in tests: GFN levels and log fixtures only (`test_monitor.py`, `test_orcamon.py:2154`);
    every ORCA level in the tests uses `uhf = 0` (the `toml` base in
    `test_check_reads_a_crest_toml`, the derived `o1`, `o3`, `h1`, `x2`, `c2`).
  - `--mult` with `--method orca`: no test passes it today.
- `tests/test_orcamon.py`, `test_derive_writes_a_crest_job`: the `refusals` list (one `check`
  for all entries) holds the ORCA entries, among them
  `(["--crest", "ancopt", "--method", "orca", "--orca-cmd", str(fake), "--orca-input", "r2scan-3c"], "--orca-input must be an ORCA ! line")` (10508-10510).
- `test_the_docs_describe_running_xtb_and_crest`: two ORCA checks built from `missing` and
  `stale` word lists (11201-11215).
- `README.md`: the paragraph starting `**A level that calls ORCA.**` (820-838).
  `src/orcamon/skill/crest.md`: `## An ORCA level`, first paragraph (61-68).

## Conventions

- Tests are `check("<sentence>", <bool>, <evidence>)` calls; a pass count is the `^  pass`
  lines. Entries added to a list that is checked once (`refusals`) change no count.
- Line numbers are as of `f9e1288`; find the code by the name or quoted text beside them.

---

# Phase 1 — the fix

### CS1 — derive and check refuse an open-shell ORCA level; a missing orca_cmd is an error

**Why:** CREST 3.0.2 gives ORCA the level's `uhf` as the multiplicity (§ Facts, Spin), so
`derive --method orca --mult 3` writes a job ORCA runs as a doublet, and `check` passes it; a
level with no `orca_cmd` gets only a warning, though CREST then cannot start ORCA (§ Facts, No
`orca_cmd`).
**Depends on:** none.
**Files:** `src/orcamon/core/cresttoml.py`; `src/orcamon/cli/commands.py`; `tests/test_orcamon.py`.

**Do:**
1. `cresttoml.check_crest_job`, the ORCA-level loop: replace the `cmd is None` **warning** with
   the error `Finding("crest_orca_cmd", "no orca_cmd: CREST 3.0.2 then calls `orc` and never starts ORCA; give orca_cmd, the ORCA binary's path")`.
   The non-string branch stays as it is.
2. In the same loop, after the `orca_cmd` block: `uhf = level.get("uhf")`; when `uhf` is an `int`
   (not a `bool`) and `uhf != 0`, append the error
   `Finding("crest_orca_spin", f"uhf {uhf} on an ORCA level: CREST 3.0.2 gives ORCA the uhf value as the multiplicity, so ORCA would not run the spin you asked for; orcamon supports closed-shell ORCA levels only (uhf = 0)")`.
   When `"multiplicity"` is a key of the level, append
   `Finding("crest_orca_spin", "multiplicity on an ORCA level: CREST 3.0.2 reads it as uhf; orcamon supports closed-shell ORCA levels only (uhf = 0)")`.
   Add one sentence on both rules to `check_crest_job`'s docstring.
3. `commands._derive_command_job`: right after the `if charge is None or mult is None:` refusal,
   when `args.method == "orca"` and `mult != 1`, raise
   `UsageError(f"--method orca needs a closed-shell job, multiplicity 1 (this one is {mult}): CREST 3.0.2 gives ORCA the uhf value as the multiplicity")`.
4. `tests/test_orcamon.py`, `test_check_reads_a_crest_toml`: change the existing check
   `"an ORCA level with no orca_cmd exits 0 with a warning"` (case `orca_nocmd`, same TOML and
   template) to the sentence `"an ORCA level with no orca_cmd is an error"`, asserting exit 1 and
   a `crest_orca_cmd` entry in `doc["errors"]` (not in `warnings`). Then add one check, with
   `ok` built as the existing ORCA cases build it (`method = "orca"`, `orca_cmd = "/x/orca"`,
   `orca_template = "job.orcatemplate"`, template `"! r2scan-3c\n"`):
   `run("spin_uhf", ok.replace("uhf = 0", "uhf = 1"), …)` and
   `run("spin_mult", ok.replace("uhf = 0", "multiplicity = 2"), …)` each exit 1 with a
   `crest_orca_spin` error, and the existing `uhf = 0` case `orca_ok` still has `errors == []`.
5. `test_derive_writes_a_crest_job`: add to `refusals`
   `(["--crest", "ancopt", "--method", "orca", "--orca-cmd", str(fake), "--orca-input", "! x", "--mult", "3"], "--method orca needs a closed-shell job")`.

**If unsure:** `diol`'s 80 electrons (26 atoms; *measured* from `DIOL_XYZ`) allow multiplicity 3, so the refusal in step 3 is what the
test meets, not a parity error; if the message the test sees is a parity error, the refusal sits
in the wrong place: it must come right after charge and multiplicity are known. If `ok` in
`test_check_reads_a_crest_toml` holds no `uhf = 0` line, build the two cases from the `toml`
base string (which holds `uhf = 0`) with the ORCA keys added, and note it as a deviation.

**Acceptance:**
- The renamed `orca_nocmd` check passes (exit 1, `crest_orca_cmd` in `errors`); the new spin
  check passes; the `refusals` check passes with the new entry; no other check changed.
- `grep -n "CREST runs \`orca\` from PATH" src/orcamon/core/cresttoml.py` prints nothing; no match is allowed, since the sentence existed only in the warning step 1 replaces.
- The `### Smoke checks` row prints exactly `*xyz 0 1  # charge and multiplicity (2S+1)`,
  `open-shell derive exit 2` and `guard not called`.
- test_monitor ends `527 pass` / `0 failure(s)`; test_orcamon ends `872 pass` / `0 failure(s)`.

---

### CS2 — the README and the skill say ORCA levels are closed-shell only

**Why:** README.md's `**A level that calls ORCA.**` paragraph and crest.md's `## An ORCA level`
say the charge and multiplicity come from the level, with no word that open-shell jobs are
refused or why; an agent would offer one and meet the CS1 refusal.
**Depends on:** CS1.
**Files:** `README.md`; `src/orcamon/skill/crest.md`; `tests/test_orcamon.py`.

**Do:**
1. `README.md`, the `**A level that calls ORCA.**` paragraph: after the sentence ending
   "which it removes afterwards.", insert: "An ORCA level is closed-shell only: CREST 3.0.2 gives
   ORCA the level's `uhf` as the multiplicity, so `derive --method orca` refuses a multiplicity
   other than 1 and `check` reports an ORCA level whose `uhf` is not 0 (`crest_orca_spin`). A
   level with no `orca_cmd` is an error too: that CREST then cannot start ORCA."
2. `src/orcamon/skill/crest.md`, `## An ORCA level`, first paragraph: replace "The charge and
   multiplicity come from the job." with "The charge comes from the job, and the job must be
   closed-shell: CREST 3.0.2 gives ORCA the `uhf` value as the multiplicity, so `derive` refuses
   any other multiplicity than 1; for an open-shell job, offer a plain ORCA job instead." Keep
   the file under 100 lines.
3. `test_the_docs_describe_running_xtb_and_crest`: add `"closed-shell"` and `"crest_orca_spin"`
   to the README check's `missing` word list, and `"closed-shell"` to the skill check's. Same two
   checks, same sentences.

**If unsure:** the inserted text is given in full; change wording only to fit a line, never the
facts (closed-shell only, the reason, the refusal, the error code).

**Acceptance:**
- `grep -c "closed-shell" README.md src/orcamon/skill/crest.md` prints at least `1` for each.
- The two docs checks pass with the longer word lists; `test_the_skill_examples_run`,
  `test_the_skill_follows_the_authoring_guide` and `test_the_skill_is_general` pass.
- test_monitor ends `527 pass` / `0 failure(s)`; test_orcamon ends `872 pass` / `0 failure(s)`.

---

## Out of scope

1. Open-shell ORCA levels through CREST: they wait for a CREST release that passes `uhf + 1`;
   re-measure with the smoke check's stand-in before lifting the refusal.
2. Making CREST 3.1 keys (`orca_input`, `orca_memory`, `orca_maxcore`, `ncores`, a level's
   `threads`) errors instead of warnings, although the installed CREST stops on each.
3. Reporting the `uhf`-as-multiplicity and template-garbling bugs to CREST upstream.
4. A real-ORCA check of the `--oversubscribe` CREST adds to a `PAL` run (a *person* check).

## Progress template

```markdown
# Closed-shell ORCA levels — Progress

Plan: `docs/plans/PLAN_ORCAMON_CREST_ORCA_SPIN.md`. Branch `master` from `master` (`f9e1288`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| CS1 refuse open-shell ORCA levels; missing orca_cmd is an error | TODO | | | |
| CS2 README and skill: closed-shell only | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 527 | 871 |
| CS1 | 527 | 872 |
| CS2 | 527 | 872 |

## Gates

## Deviations (plan said → evidence → what was done)

## Untested assumptions

## Log

## Backlog
```
