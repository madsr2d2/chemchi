# Direct full OptTS and per-stage core resource policy

## Status

Accepted.

## Context

Across four realistic cached `explore --ts` runs (`live-582/model`, `expanded-gold/r100`, `expanded-gold/bulky`, `expanded-gold/r30_gold`), OptTS (`ts-active` + `full`) accounted for 52–70% of total compute. Profiling all 13 cached explore trees (54,998 ORCA-seconds total) and running a 100%-coverage live ORCA A/B test on every converged `ts-active` passing grid across four complete systems (147 jobs) showed:

1. **`ts-active` + `ts-active-retry` failed 78–93% of the time and was slower even when it succeeded:**
   - Convergence rate of `ts-active`: 7.3% on `model` (35/480), 9.5% on `r100` (61/641), 8.9% on `bulky` (43/485), 21.5% on `r30_gold` (29/135); 99.8% of failures hit `MaxIter 100` and were discarded before `full` started from the raw grid guess `guess.xyz`.
   - On the 147 converged `ts-active` passing grids across `model` (35), `bulky` (40), `r30_gold` (28), and `tmp-2` (44), running `full` directly from `guess.xyz` found a valid 1-imaginary-mode TS on **141/147** (100% of non-retry starts; 136 exact same saddles within 2 kJ/mol and 30 cm⁻¹) and was **3.1–7.1× faster** (`379 s` vs `1,562 s` on that subset alone).
   - Dropping `ts-active` + `ts-active-retry` saves **38.0%** of total OptTS compute across all 13 trees (`-27.4%` `model`, `-33.9%` `bulky`, `-48.7%` `r100`, `-53.7%` `r30_gold`, `-60.8%` `tmp-2`).

2. **`full-unconverged` retry (`MaxIter 300`, `Recalc_Hess 20`) consumed 21.7% of all OptTS compute** (`31.1%` on `model`, `22.8%` on `bulky`, `14.4%` on `r100`):
   - Across all 13 trees (148 distinct `≤150 kJ/mol` reactions), 5 of the 8 winning `≤150` retries converged in `≤95` cycles (`14, 80, 82, 86, 95`). Capping the lowest-gradient retry at `MaxIter 100` with `Recalc_Hess 40` keeps the non-degenerate rescues while removing ~75% of retry cost.

3. **Unbounded `attempt-3+` retries consumed 12.1% of OptTS** (`12.4%` `model`, `19.7%` `r100`, `10.9%` `bulky`):
   - On `tmp-7`, `attempt-3` succeeded only after `attempt-1` and `attempt-2` both converged and were stepped aside for `NO_CHANGE` IRC. Capping failed OptTS/gate attempts at 2 per grid scan while exempting IRC step-asides (`NO_CHANGE` / `ION_PAIR`) preserves `tmp-7` and removes runaway retry cost.
   - Combined offline savings (non-overlapping exact union across 13 trees): **-57.7% OptTS** (`-53.6%` `model`, `-66.5%` `r100`, `-53.9%` `bulky`, `-60.8%` `r30_gold`).

4. **Per-stage thread allocation and `KMP_BLOCKTIME` (previously measured in #431):**
   - 24 copies of a 60-cycle 26-atom OptTS took `8.4 s` at `24×1` vs `12.5 s` at `12×2`; `8×1` took `16.6 s` vs `4×2` `25.7 s`.
   - One 26-atom gradient at `1/2/8` threads took `48/72/79 ms` at default `KMP_BLOCKTIME=0` vs `52/29/25 ms` at `KMP_BLOCKTIME=100000` (helping when a job runs with spare cores at `threads > 1`, neutral or worse under full load).

## Decision

1. **Direct full OptTS:** Remove the `ts-active` and `ts-active-retry` stages. Each guess starts `full` OptTS directly from the grid guess (`MaxIter 300`, `Recalc_Hess 40`), writing `full/attempt.json` (with read fallback to legacy `ts-active/attempt.json`).
2. **Bounded lowest-gradient retry:** Retain one lowest-gradient retry in `_retry_unconverged`, capped at `RETRY_MAX_ITER = 100` with `RETRY_RECALC_HESS = 40`.
3. **Failed-attempt cap:** Cap failed OptTS/gate attempts at `MAX_FAILED_ATTEMPTS = 2` per grid scan (`long-donor/` rescans receive their own 2-failure budget). Attempts moved aside with an `irc/` folder (`NO_CHANGE` / `ION_PAIR`) do not consume this budget.
4. **Per-stage resource policy and unified physical-core detection:**
   - Replace fixed `ROUTE_THREADS = 2` with `stage_resources(jobs, cores)`: for a nonempty stage of `jobs` runnable items under `cores`, `workers = min(jobs, cores)` and `threads = max(1, min(8, cores // workers))`.
   - Single-thread ORCA inputs omit `%pal`; multi-thread inputs write `%pal nprocs N end`.
   - `child_env(base_env, threads)` sets `OMP_NUM_THREADS`, `MKL_NUM_THREADS`, `OMP_STACKSIZE="1G"`, and injects `KMP_BLOCKTIME=100000` only when `threads > 1` and `KMP_BLOCKTIME` is absent from `base_env` (preserving any user-supplied value including empty string, and never injecting it for 1-thread jobs or CREST).
   - Resumed ORCA inputs preserve their bytes verbatim; their thread count is read through `orca_input.read_input`, enforced against `--cores` via `CoreBudget`, and refused before launching if any single preserved input exceeds `--cores`.
   - Unify physical-core detection in `inputcheck.physical_cores()` (positive `CHEMCHI_MACHINE_CPUS` override, then `/proc/cpuinfo`, then `lscpu`, then `os.cpu_count()`, returning `None` if unavailable; exploration falls back to `1`).

## Consequences

- `explore --ts` OptTS compute drops by ~55% before stacking throughput gains from 1-thread/job concurrency, and legacy trees holding `ts-active/` remain readable by `explore --status` and resumable via `ATTEMPT_PARTS`.
- ADR 0067's `RETRY_RECALC_HESS = 20` / 300-cycle retry parameters are superseded by `RETRY_MAX_ITER = 100`, `RETRY_RECALC_HESS = 40`.
