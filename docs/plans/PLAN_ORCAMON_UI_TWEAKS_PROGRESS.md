# TUI tweaks (UW1–UW3) — Progress

Plan: `docs/plans/PLAN_ORCAMON_UI_TWEAKS.md`. Branch `master` from `master` (`1bb0d42`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| UW1 convergence dot only | DONE | 6ea139f | 1 | 463/354 pass, 0 failures; no deviations |
| UW2 resizable side column | DONE | c03eba8 | 1 | 354/468 pass, 0 failures (5 new checks); no deviations |
| UW3 README keys | DONE | afe81c7 | 1 | 354/468 pass, 0 failures; arrow-glyph premise deviation accepted |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (354 pass) | 0 failure(s) (463 pass) |
| after UW1 | 0 failure(s) (354 pass) | 0 failure(s) (463 pass) |
| after UW2 | 0 failure(s) (354 pass) | 0 failure(s) (468 pass) |
| after UW3 | 0 failure(s) (354 pass) | 0 failure(s) (468 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

- UW3: plan said the README already uses `←`/`→` arrows for the chart/geometry keys → `rg $'\u2190|\u2192' README.md` exits 1 at base; it uses the words `left/right` and `ctrl+arrows` → wrote `alt+←`/`alt+→` anyway (the plan's explicit key text, matching the app's `?` panel `⌥← →`); reviewer accepted.

## Log

- 2026-10-04T12:38:05Z UW1 DONE (6ea139f, round 1): reviewer PASS; suites 354/463 pass, 0 failures; no deviations.
- 2026-10-04T12:47:07Z UW2 DONE (c03eba8, round 1): reviewer PASS; suites 354/468 pass, 0 failures; no deviations.
- 2026-10-04T12:53:21Z UW3 DONE (afe81c7, round 1): reviewer PASS; suites 354/468 pass, 0 failures; arrow-glyph premise deviation accepted.

## Backlog

- `#side` CSS width at `app.py:1939` and `SIDE_WIDTH_DEFAULT` are two separate literals of 36; they could drift apart.
- If the terminal is resized after the user has widened the side column, `side_width` is not re-clamped to the new `size.width - GEOMETRY_MIN_WIDTH` limit; the limit applies only on the next keypress.
- `README.md` Keys paragraph has a short line ("agent's last `orcamon focus`. `?` lists every"); cosmetic only.
