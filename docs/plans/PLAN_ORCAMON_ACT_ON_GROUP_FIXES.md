# orcamon — fixes from the act-on-group run review (AF1–AF5)

**Written:** 2026-10-05. **Verified against:** `master` at `b492d3b`
(`git status --porcelain` empty; both suites run: 472 and 633 passes; `core/bondorders.py`,
`core/selection.py` (`cuts`, `clean_cuts`), `core/xtblog.py` (`XtbState`), `core/inputcheck.py`,
`cli/commands.py` (`cmd_select`, `cmd_edit`), `cli/__init__.py`, `tui/app.py` (`_nudge`,
`action_write_draft`, `show_draft`), the README and the skill read; the xtb bug reproduced
with a hand-built job; the small-ring rule prototyped on 6-, 8-, 9- and 12-membered rings;
the renderer timing test run alone five times).
**Branch:** `master` (current branch; CLAUDE.md says commit straight to master).
**Progress file:** `docs/plans/PLAN_ORCAMON_ACT_ON_GROUP_FIXES_PROGRESS.md` (template at the end).

The review of AG1–AG10 (`docs/plans/PLAN_ORCAMON_ACT_ON_GROUP_PROGRESS.md`) found two real
problems and a handful of small ones. xtb bond orders are read from `<stem>.wbo`, so a run
logged to `slurm-7.out` never finds the plain `wbo` xtb wrote (the AG plan's Facts gave that
rule; the AG9 test was bent to match it). And a cut bond counts as a "ring" cut whenever the bond
lies on any cycle, so on the person's QM/XTB jobs — a 130-atom macrocycle — `check` warns
`qm_boundary_cut … ring` on every job, and `select --clean-cuts` would swallow the whole
macrocycle. This plan fixes both, makes a flaky timing test robust, and finishes three small TUI
and CLI rough edges. The goal a deviation must still meet: a "ring" cut means a bond in a small
ring a link atom should not split, and xtb bond orders come from the file xtb actually wrote.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| monitor suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` | last line `0 failure(s)` (472 `pass` lines) | ~2 s |
| orcamon suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py` | last line `0 failure(s)` (633 `pass` lines) | ~95 s |

Count passes with `... | grep -c '^  pass'`. Run `test_orcamon.py` with a 300 s timeout. Every
task runs both suites. Neither suite starts ORCA or reads real jobs.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a fact in § Facts is wrong in a way that changes a task's design;
- an existing test's expected value has to change other than the ones a task names
  (AF1: the AG9 `slurm-7.wbo` fixture; AF3: the 250 ms bound; AF4: the `w` hint text);
- a change would need `REPORT_SCHEMA`, `STEER_SCHEMA` or a JSON key changed or removed;
- a hand-derived expected value disagrees with the code while the code follows the task's
  algorithm exactly: report both numbers, do not edit the expectation.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never start, stop or signal a real ORCA job; never read real jobs in tests (repo rule).
- Never import numpy, PIL, Textual or Rich at module level in `src/orcamon/core/` or
  `src/orcamon/cli/`.
- Never put a line starting `orcamon ` inside a fenced block in `src/orcamon/SKILL.md`.
- Never define the same top-level name in both test files.
- Never loosen, delete or skip an assertion other than the ones a task names; never `git push`.
- No project-specific paths, job names or chemistry in the package or the skill.

## Scope

**In scope:** the xtb `wbo` name; the small-ring rule for cut bonds (in `select`, `--clean-cuts`
and `check`), with its docs; the renderer timing bound; stepping a TUI move through zero, the
`w` hint, the group on a written move draft; the message for `--by` with `--until-clear`.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | An xtb run's bond orders are read from `<namespace>.wbo`, or `wbo` when the run has no namespace, where the namespace is the one xtb's own command line gave (`XtbState.namespace`), not the job's stem. | planner, 2026-10-05 (review finding; reproduced) |
| D2 | A cut bond has the `ring` reason only when it lies on a ring of at most `SMALL_RING = 8` atoms (the smallest ring through the bond). A bond that only lies on a larger ring — a macrocycle's backbone — is not a ring cut: a link atom there is fine. `--clean-cuts` adds the atoms of that smallest ring for a ring cut, not the whole ring system. `--ring-system` (a selection step) is unchanged. | planner, 2026-10-05 (proposed in the review with 8; the person asked for the plan without changing it) |
| D3 | `test_the_renderer_is_fast_enough` keeps the fastest of five warm renders in CPU time and its bound rises from 250 ms to 500 ms. Measured alone it is 118–149 ms; it failed under load in two runs' reviews; a real regression is a multiple, which 500 ms still catches. | planner, 2026-10-05 |
| D4 | `+`/`-` on a TUI move preview step over 0 Å (from 0.25 to −0.25 and back): a 0 Å move is refused, so the step must not land on it. | planner, 2026-10-05 |
| D5 | The `w` hint names `t`: `nothing to write: e, +/- or t makes a draft first`. A draft written from a move preview is shown with its group highlighted (the focus request carries `group`). | planner, 2026-10-05 |
| D6 | `edit --move-group` with both `--by` and `--until-clear` says `--by and --until-clear cannot be combined: give one`; with neither it keeps `--move-group needs --by or --until-clear`. | planner, 2026-10-05 |
| D7 | Tasks run AF1 → AF5 in order, each one commit on `master` with its task ID in the message. | planner, 2026-10-05 |

## Facts (verified 2026-10-05)

**Environment.** Repo `/home/madsr2d2/dev/orcamon`; `.venv/bin/python` (3.12); Textual 8.2.8.
Tests are plain functions run from the explicit list under `if __name__ == "__main__":` at the
bottom of each test file; `check(label, ok, detail)` records a pass or FAIL line.

**xtb bond orders.** `src/orcamon/core/bondorders.py:114`:
`namespace = None if job.state.stem == job.state.program else job.state.stem`, then
`read_wbo(job.state.path / (f"{namespace}.wbo" if namespace else "wbo"), len(point.atoms))`.
`core/xtblog.py`: `class XtbState(JobState)` has `namespace: str | None = None`, set from
`--namespace NAME` on xtb's command line in the log; `result_geometry_file` already carries the
namespace (`fast.xtbopt.xyz`). The xtb branch is reached only when the log named a result
geometry, so the job always has a parsed log there. Reproduced: a directory with
`slurm-7.out` = `XTB_OPT_LOG`, `xtbopt.xyz` = `WATER_XYZ` and `wbo` =
`"           2           1  0.9\n"`, loaded as
`Job(d, "slurm-7", d.parent, program="xtb", log="slurm-7.out")` and refreshed with
`job.refresh(Liveness(False, "process"))`, has `job.state.namespace is None`,
`job.file_geometry.source == "xtbopt.xyz"`, and `bondorders.for_point(job, job.file_geometry)`
returns `None` today. The AG9 CLI test (`tests/test_orcamon.py:5505–5510`) writes
`xtb_slurm/slurm-7.wbo` with a comment explaining the stem rule; `_runs_tree`'s `xtb_slurm` run
has stem `slurm-7` and no namespace.

**Cut bonds.** `src/orcamon/core/selection.py`: `cuts(atoms, adj, sel, ring=None)` (line 311)
adds `"ring"` when `(min(i, o), max(i, o)) in ring`, with `ring = ring_bonds(adj)` (every
non-bridge bond) by default; `Cut.clean`'s docstring (line 307) says "not in a ring";
`clean_cuts(atoms, adj, sel)` (line 338) computes `ring = ring_bonds(adj)` and, for a ring cut,
adds `ring_system(adj, c.outside, ring)`. Callers of `cuts`: `selection.clean_cuts`,
`cli/commands.py:911–912` (`ring = selection.ring_bonds(adj)`;
`found = selection.cuts(atoms, adj, sel, ring)`), `core/inputcheck.py:168` (no `ring`
argument). The module docstring states the cut reasons (GS D8). Help text
`cli/__init__.py:190–191`: `--clean-cuts` "grow until every cut bond is a single C-C bond outside
a ring". Docs that define the reason: `README.md:556–561` ("`ring`, or `short C-C` … A clean cut
is a single C-C bond outside a ring, at least 1.45 Å long"), the `orcamon select` help block in
the README command reference (`README.md:1052`), `src/orcamon/SKILL.md:361–362` ("single C-C
bond outside a ring") and `:366` (the reason list).

**Prototype of the small-ring rule** (this function, on `selection.adjacency(n, bonds(atoms))`
of regular n-gons of carbon with 1.5 Å sides, radius `1.5 / (2 sin(π/n))`, atom k at angle
`2πk/n` in the xy plane): `small_ring(adj, 0, 1)` is all six atoms for n = 6, all eight for
n = 8, `None` for n = 9 and n = 12; each n-gon has exactly n bonds. A hexagon (n = 6, atom 0 at
(1.5, 0, 0)) plus a pendant `C (3.0, 0, 0)` (atom 6) has bonds
`[(0,1), (0,5), (0,6), (1,2), (2,3), (3,4), (4,5)]`.

**Timing test.** `tests/test_monitor.py:1755` `test_the_renderer_is_fast_enough`: five warm
renders of 140 atoms at 940×900, `elapsed = min(runs)` in CPU ms, check label
`"140 atoms at 940x900 in under 250 ms (generous; measured below, CPU time)"`, condition
`elapsed < 250`. Five runs alone on this machine (32 CPUs, load ~6): 122, 145, 119, 149, 149 ms.

**TUI.** `src/orcamon/tui/app.py`: `GROUP_MOVE_STEP = 0.25`; `_nudge(self, sign)` (line 1177)
starts `if self.draft is not None and self.draft.group is not None:
self.preview_move(self.draft.target + sign * GROUP_MOVE_STEP); return`; `action_write_draft`
notifies `"nothing to write: e or +/- makes a draft first"` (line 1290; asserted in
`tests/test_orcamon.py:2747`); `_draft_keywords_entered` ends
`self.app.show_draft(written.input, draft.picked)` (line 1358); `MonitorApp.show_draft(self,
inp_path, atoms)` (line 2369) queues `{"id": None, "file": …, "atoms": list(atoms), "_since": …,
"_own": True}` and calls `_check_focus()`, which applies a request's `group` list when present
(GS9). `DraftEdit.group` is the moved atoms of a move draft, `None` otherwise.
`test_the_tui_previews_a_group_move` (AG3) drives `t`, `plus`, `minus` on the `MOVE_ATOMS` job.

**CLI.** `cli/commands.py:1025–1027` in `cmd_edit`:
`if (args.by is None) == (args.until_clear is None): raise UsageError("--move-group needs --by or --until-clear")`;
`tests/test_orcamon.py:4633` asserts that message for the case with neither.

---

# Phase 1 — Correctness

### AF1 — Read xtb's `wbo` under the run's real namespace

**Why:** § Facts "xtb bond orders": a run logged to `slurm-7.out` looks for `slurm-7.wbo`, which
xtb never writes, so `select` and `connectivity` never show its Wiberg orders (D1).
**Depends on:** none.
**Files:** `src/orcamon/core/bondorders.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. In `for_point`'s xtb branch replace the stem rule with
   `namespace = getattr(job.state, "namespace", None)`; keep
   `f"{namespace}.wbo" if namespace else "wbo"`. Update the function's docstring and the module
   docstring's D9 paragraph: the namespace is the one on xtb's command line, not the job's stem.
2. In the AG9 test (`tests/test_orcamon.py` ~5505), write `xtb_slurm/wbo` with the same two lines
   instead of `slurm-7.wbo`, also write `xtb_slurm/slurm-7.wbo` with
   `"           2           1  0.5\n           3           1  0.5\n"` (a decoy that must not be
   read), and replace the comment with one saying xtb writes a plain `wbo` unless its command
   line named a namespace. The existing assertions (0.9624 and 0.95, `, bond order 0.96` and
   `, bond order 0.95`) stay as they are.
3. Add `test_xtb_bond_orders_follow_the_namespace` to `tests/test_monitor.py` (and the run list),
   built as in § Facts: the plain `wbo` case, then `job.state.namespace = "fast"` with
   `fast.wbo` = `"           3           1  0.7\n"` beside it.

**Acceptance:**
- In the new test: with `wbo` present, `for_point(job, job.file_geometry)` gives
  `source == "Wiberg"`, `orders == {(0, 1): 0.9}`, `covered == {0, 1, 2}`; after
  `job.state.namespace = "fast"`, it gives `orders == {(0, 2): 0.7}`; with `fast.wbo` removed it
  gives `None` (a namespaced run does not fall back to the plain file).
- The AG9 test passes with the decoy present (the orders come from `wbo`).
- Both suites `0 failure(s)`; orcamon 633 (the AG9 test gains no checks), monitor ≥ 475.

### AF2 — A ring cut is a cut through a small ring

**Why:** § Facts "Cut bonds": any bond on a cycle is a ring cut, so every QM/XTB job on a
macrocycle gets `qm_boundary_cut … ring` warnings and `--clean-cuts` would add the whole
macrocycle's ring system (D2).
**Depends on:** none.
**Files:** `src/orcamon/core/selection.py`, `src/orcamon/cli/commands.py`,
`src/orcamon/cli/__init__.py`, `README.md`, `src/orcamon/SKILL.md`, `tests/test_monitor.py`.

**Do:**
1. In `core/selection.py` add `SMALL_RING = 8` (comment: D2, a link atom should not split a ring
   this small; a macrocycle backbone is fine) and this function, verbatim apart from the
   docstring (`deque` from `collections`):
   ```python
   def small_ring(adj: list[list[int]], i: int, j: int, limit: int = SMALL_RING) -> frozenset[int] | None:
       prev = {j: None}
       queue = deque([(j, 0)])
       while queue:
           v, depth = queue.popleft()
           if depth + 1 >= limit:
               continue
           for w in adj[v]:
               if v == j and w == i:
                   continue
               if w in prev:
                   continue
               prev[w] = v
               if w == i:
                   path, x = [], i
                   while x is not None:
                       path.append(x)
                       x = prev[x]
                   return frozenset(path)
               queue.append((w, depth + 1))
       return None
   ```
   Docstring: the atoms of the smallest ring through the bond i–j when it has at most `limit`
   atoms, else None (a breadth-first search from j to i that does not use the bond itself).
2. `cuts(atoms, adj, sel)`: drop the `ring` parameter; the `ring` reason is added when
   `small_ring(adj, i, o) is not None`, in the same place in the reason order. Update
   `Cut.clean`'s docstring ("not in a ring of at most 8 atoms") and the module docstring's
   reason list.
3. `clean_cuts`: drop `ring = ring_bonds(adj)`; for a cut whose reasons include `ring`, add
   `small_ring(adj, c.inside, c.outside)` (never None there) instead of `ring_system(...)`.
   Update its docstring.
4. `cli/commands.py` `cmd_select`: call `selection.cuts(atoms, adj, sel)`; delete the `ring`
   local when nothing else in the function reads it (check with a search before deleting).
5. `cli/__init__.py`: `--clean-cuts` help becomes
   "grow until every cut bond is a single C-C bond outside a ring of up to 8 atoms". README: in the
   cut-reason paragraph say `ring` (the bond lies on a ring of at most 8 atoms; a macrocycle's
   backbone is not one) and "a single C-C bond outside a small ring", and replace the
   `orcamon select` help block with `COLUMNS=90 .venv/bin/python -m orcamon select --help`.
   `SKILL.md` lines 361–362 and 366: the same two changes in the skill's words.
6. Add `test_a_macrocycle_bond_is_not_a_ring_cut` to `tests/test_monitor.py` (and the run list)
   with the n-gons and the hexagon-plus-pendant of § Facts (a helper inside the test builds an
   n-gon).

**Acceptance (`test_a_macrocycle_bond_is_not_a_ring_cut`):**
- `small_ring(adj6, 0, 1) == frozenset(range(6))`, `small_ring(adj8, 0, 1) == frozenset(range(8))`,
  `small_ring(adj9, 0, 1) is None`, `small_ring(adj12, 0, 1) is None`.
- `cuts(n12, adj12, {0})` gives two cuts, `(0, 1)` and `(0, 11)`, both with `reasons == ()`
  (distances 1.5 within 1e-9); `cuts(n8, adj8, {0})` gives both with `reasons == ("ring",)`;
  `cuts(n9, adj9, {0})` gives both clean.
- `clean_cuts(hexagon_plus_pendant, adj, {0}) == frozenset(range(6))`;
  `clean_cuts(n12, adj12, {0}) == frozenset({0})`.
- The existing selection, select and check tests pass unchanged (their rings have 3 and 4
  atoms); `test_the_skill_reference_matches_the_parser` passes; both suites `0 failure(s)`.

---

# Phase 2 — Robustness and rough edges

### AF3 — A timing bound that survives a loaded machine

**Why:** `test_the_renderer_is_fast_enough` failed under load in two runs' reviews while it
measures 118–149 ms alone against a 250 ms bound (§ Facts "Timing test", D3).
**Depends on:** none.
**Files:** `tests/test_monitor.py`.

**Do:**
1. Change the bound to 500 ms: condition `elapsed < 500` and the label
   `"140 atoms at 940x900 in under 500 ms (generous; measured below, CPU time)"`. Extend the
   comment above it: measured alone 118–149 ms on the development machine; the bound is about
   3× that because a loaded machine inflates even CPU time, and a real regression is a multiple.
2. Change nothing else in the test.

**Acceptance:**
- `git diff` of the task touches only that check's condition, label and comment.
- `HERDR_ENV=0 .venv/bin/python -c "import sys; sys.path.insert(0, 'tests'); import test_monitor as t; t.test_the_renderer_is_fast_enough()"`
  prints two `pass` lines.
- Both suites `0 failure(s)` with unchanged counts.

### AF4 — TUI move preview: step over zero, name `t`, show the group

**Why:** a move preview stepped with `-` stops at +0.25 Å because 0 Å is refused, so it can
never reach the negative side by stepping (D4); the `w` hint does not mention `t`, and a written
move draft is shown without the group that moved (D5).
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `_nudge`, move branch: `target = self.draft.target + sign * GROUP_MOVE_STEP`; when
   `abs(target) < 1e-9`, add `sign * GROUP_MOVE_STEP` once more; then
   `self.preview_move(target)`.
2. `action_write_draft`'s hint becomes `"nothing to write: e, +/- or t makes a draft first"`;
   update the expectation at `tests/test_orcamon.py:2747` to that text (the only expected value
   this task changes).
3. `MonitorApp.show_draft(self, inp_path, atoms, group=None)`: when `group` is given, the queued
   request gains `"group": sorted(group)`. `_draft_keywords_entered` calls
   `self.app.show_draft(written.input, draft.picked, group=draft.group)`.
4. Extend `test_the_tui_previews_a_group_move` (AG3) with the checks below.

**Acceptance:**
- In the AG3 test, after a preview at 0.25 Å (`t`, backspace ×5, `0.25`, enter): `minus` →
  `geometry.draft.target == -0.25` and the previewed O at x = 3.75 (within 1e-9); `plus` →
  `target == 0.25` (O at 4.25).
- `w` with no draft notifies `nothing to write: e, +/- or t makes a draft first`.
- Writing a move draft through `w` (directory prompt, then the keywords prompt, as the existing
  TUI draft test answers them) shows the draft job with `geometry.group == {2, 3, 4}` once
  the focus is taken.
- Both suites `0 failure(s)`.

### AF5 — Say that `--by` and `--until-clear` exclude each other

**Why:** giving both gets "needs --by or --until-clear", which reads as if neither was given
(D6).
**Depends on:** none.
**Files:** `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. In `cmd_edit`'s `--move-group` checks, before the existing one: when both `args.by` and
   `args.until_clear` are set, `raise UsageError("--by and --until-clear cannot be combined: give one")`;
   the existing check then only fires when neither is set (its message is unchanged).
2. Add the check below to `test_edit_moves_a_group` (AG2).

**Acceptance:**
- `edit mv --move-group 2:4 --away-from 0:1 --by 1 --until-clear 2 -o <tmp>/x.xyz` exits 2 with
  `--by and --until-clear cannot be combined: give one` in stderr and writes nothing.
- The existing neither-given check (`tests/test_orcamon.py:4633`) passes unchanged.
- Both suites `0 failure(s)`.

---

## Out of scope

1. Choosing a different small-ring limit per call (a `--ring-limit` option).
2. Any change to `--ring-system`, `ring_bonds` or `ring_system` themselves.
3. Reading CREST's `wbo`.
4. Other timing tests.
5. The dropped review items: the `--until-clear 0` JSON note, the AG5 test title, the AG3
   prompt-timing note and the Mayer block left open at end of file.

## Progress template

```markdown
# Act-on-group fixes (AF1–AF5) — Progress

Plan: `docs/plans/PLAN_ORCAMON_ACT_ON_GROUP_FIXES.md`. Branch `master` from `master` (`<sha>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| AF1 xtb wbo namespace | TODO | | | |
| AF2 small-ring cuts | TODO | | | |
| AF3 timing bound | TODO | | | |
| AF4 TUI move polish | TODO | | | |
| AF5 --by with --until-clear | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (472 pass) | 0 failure(s) (633 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
