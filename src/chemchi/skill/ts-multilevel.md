# A transition state on a multilayer host

A transition-state search on a multilayer system -- a reactive QM region
embedded in a floppy QM/XTB or QM/MM host -- is not the single-level search of
`new-jobs.md`. The host brings soft modes and model curvature: a full Hessian of
the whole system can carry several negative eigenvalues, and a saddle found at
a lower level can arrive at the project level with none. This file is the whole
procedure, from the xtb endpoints to a quoted barrier, in one request.

It is judgement, not a command: chemchi writes the jobs, and the choices below
are the work. The agent never volunteers this procedure; it starts when the
person asks for a multilevel TS search.

## Contents

- Before the first job
- The questions, one round at the start
- The host policy
- The chain
- The second round
- The keywords
- The naming rule
- Judging the result
- What to report
- What not to do

## Before the first job

The procedure needs an **xtb surface**: an xtb-level transition state and its
IRC give the RC and PC guesses the scan is built from. Find them with
`chemchi ls` and `chemchi energies` before any job is written. When either is
missing, say exactly what is missing -- the xtb TS, its IRC, or both -- and
offer the existing route instead: a new jobs pass and an IRC at the xtb level,
as `new-jobs.md` describes. Do not start the chain from a guess.

## The questions, one round at the start

Ask every choice once, through the ask-user widget, with options and your
recommendation; a wrong default silently produces a wrong number. The
recommended default is in brackets.

| ask | recommended default |
|---|---|
| the **project level** | the RC's own level |
| the **QM region** and its charge and multiplicity | the RC input's |
| the **TS-active atoms** | the person's group in `chemchi view` |
| the **reaction coordinate** and the scan grid | the RC's value to the PC's, 16 points |
| the **host policy** | (a) xtb endpoint hosts |
| the **single-point method** | the project level, with only the QM region's method upgraded |
| the **barrier's own questions** | as `barrier.md` asks them, with the earlier answers already given |

Name the QM region and the TS-active atoms back to the person in full: they
are different lists, and neither is assumed from the other. The reaction
coordinate is written as element plus ORCA's 0-based atom number, e.g.
`C1-O2`.

## The host policy

The three answers compute three different barriers:

- **(a) xtb endpoint hosts.** The TS takes the RC's host through the scan, so
  the barrier is quoted in the reactant's rotamer. This is the default.
- **(b) CREST-relaxed RC host.** Relax the RC's endpoint host first, then the
  chain runs with the relaxed RC's host, and the TS follows it. The product
  is found by descent from the scan, in that framework: do not relax the
  product's host separately, and do not run a host search around the product
  guest, because it lands in a different framework. If the person asks for a
  host-relaxed PC as well, the TS must be host-relaxed into that same
  framework (policy (c)) before any barrier is quoted, and the pair's host
  RMSD is reported: the two independently relaxed hosts are not comparable.
- **(c) (b) plus host-relax around the TS.** Run `host-relax.md` around the TS
  as well -- its winner then gets the full `OptTS Freq` of step 3 -- and
  report both barriers with the host RMSD between the two TS hosts. It is offered, never the default, and it is labelled as not yet
  exercised with this procedure.

## The chain

Every job's Note says what it is for, so a later reader can follow the chain;
`chemchi derive --note` writes it.

### 1. Minima

The RC is a plain `Opt Freq`, **all atoms free**, from its xtb endpoint. The
gate is no imaginary mode outside ±50 cm⁻¹. There is no QM-only step here:
only a saddle needs one.

The PC is not built here. Find it after the scan (2.1), by an all-free `Opt`
descent from the product side of the ridge: the first point past the ridge
toward the product, so the minimum shares the framework the RC and the TS
live in. A CREST host search around the product guest is the wrong tool: it
relaxes the host into a different framework, and a product found that way
cannot be quoted against the RC and the TS.

### 2. One round

One round is the default; a second round runs only when the saddle was
actually lost (see *The second round*).

**2.1 Relaxed scan of the reaction coordinate.** Write it from the
project-level RC, at the project level, **all atoms free**: from the RC's
value of the coordinate to the xtb PC's value, 16 points by default. The
project-level PC is not built yet (step 4), so the xtb endpoint names the
far end; on a re-scan after a project-level PC exists, its value may name it
instead, and say which was used. The scan has both uses: its maximum seeds
the `OptTS` on the reactant side (2.2), and the first point past that
maximum on the product side seeds the PC descent (step 4). Keep that point.
When the grid stops at the ridge or just short of it, extend it by one or
two points with `chemchi derive --scan-distance` rather than extrapolating a
geometry. When a second round replaces the first, keep the product-side point
from the scan of the round that holds -- the round that produced the kept TS
-- not the one from the archived `_round1` scan.

**2.2 `OptTS` from the scan maximum, only the QM region free.** Set
`%qmmm ActiveAtoms` to the QM region, so the host is held while the saddle is
found.

**2.3 `Opt` with only the host free.** Set `%qmmm ActiveAtoms` to the host --
the complement of the QM region -- so the QM region and its boundary shell are
held while the host relaxes around the saddle.

### 3. Full `OptTS Freq`

All atoms free: no `%qmmm ActiveAtoms` at all. This is the production job,
whose frequencies are reported. Before it is trusted, check that it is the
full system: `chemchi input` has no `%qmmm ActiveAtoms` line. Then check that
the frequencies exist: `freq_missing` means a finished job that asked for
frequencies has no final frequency block (the negative-eigenvalue count is the
optimizer's, not a frequency result), and `chemchi ls --attention` finds it.
`chemchi freqs` reads the modes. A partial-Hessian `OptTS` that converged is
not the answer.

### 4. The product minimum

From the product-side point of the round that holds, kept in 2.1, run a
plain `Opt` at the project level, **all atoms free** --
`pc/1_opt_from_ts_scan`, with no `%qmmm ActiveAtoms` -- and then an all-free
`Opt Freq` (`pc/3_opt_freq`) under the same gate as the RC: a converged
minimum, no imaginary mode outside ±50 cm⁻¹. Step 5 writes its single point
(`pc/4_energy_dlpno`). There is no
conformer search and no QM-only stage here: the host keeps the framework the
scan and the TS live in, because a host search changes it. Seed the `Opt`
from the scan step, never from the TS geometry itself: an `Opt` started at a
saddle has no gradient to follow.

### 5. One single point per species

Write one single point on the TS and one on the RC (and one on the PC when the
reverse barrier is wanted). It keeps the job's own layers and solvent and
upgrades **only the QM region's method**, e.g. a `QM/XTB DLPNO-CCSD(T)
def2-TZVPP def2-TZVPP/C ddCOSMO(Water)` single point on a `QM/XTB B97-3c
ddCOSMO(Water)` tree. RC and TS are then comparable.

### 6. The barrier

Continue straight into `barrier.md` with the answers already given: the
endpoints are these minima, the single-point level is the one chosen above,
and the path question is answered by *The second round* and the IRC offer.

## The second round

The trigger is the step-3 seed Hessian and the coordinate drift, not an
energy threshold. After step 2.3, start step 3 and read its seed Hessian at
cycle 1: `chemchi wait JOB --until cycle>=1`, then `chemchi show`.

- **One negative eigenvalue, and the scanned coordinate within 0.1 Å of the
  scan maximum.** The job runs on, and it is step 3.
- **Zero negative eigenvalues, or step 2.2 drifted more than 0.1 Å from the
  scan maximum.** Stop the job and run a second round. Its scan starts from
  the step-2.3 host-relaxed geometry and holds the host frozen there:
  `%qmmm ActiveAtoms` is the QM region, and the scan job's name ends `_qm`
  (`<n>_scan_<coordinate>_qm`).

A third round is never automatic: ask the person before one.

## The keywords

`%geom`, for both `OptTS` steps:

| keyword | what it does |
|---|---|
| `Calc_Hess true` | A fresh full numerical Hessian at the starting geometry. |
| `TS_Active_Atoms {atoms} end` | Widens bond detection for these atoms and their neighbours, so a forming bond longer than a normal one becomes a coordinate instead of a non-bonded contact. Costs nothing; changes no energy. |
| `TS_Active_Atoms_Factor 1.5` | By how much that cutoff is increased. Raise it if the forming bond is longer. |
| `Trust 0.3` | Adaptive trust radius (bohr), starting at 0.3. Positive updates it; ORCA's default `-0.3` is fixed. It caps a step, so it does not fix a step that is already small and oscillating. |
| `MaxIter 400` | Enough cycles for a floppy host; a search that needs more is a second-round question, not a longer job. |
| `Hybrid_Hess {atoms} end` | Never in this procedure. It optimises a **modified surface** (an Almloef model Hessian for the rest), so its eigenvalue count is not a statement about the molecule; and an in-job `Freq` beside it is **silently skipped** -- ORCA prints the IR spectrum line and then no `VIBRATIONAL FREQUENCIES` block. |
| `TS_Mode {B i j}` / `{A i j k}` / `{D i j k l}` / `{M n}` | Pins a local internal coordinate or mode. A reaction mode with host share follows the wrong object and stalls, so it is not used when the host share is above 20 %. |
| `modify_internal { ... A }` / `{ ... R }` | Add or remove one redundant internal explicitly -- the fallback when `TS_Active_Atoms` still leaves the forming bond out. |
| `Recalc_Hess N` | Recompute the Hessian every N cycles. On a floppy host each recoil re-injects the noisy block; it made things worse, so it is not used. |

`%qmmm`, for the regions:

| keyword | what it does |
|---|---|
| `QMAtoms { ... } end` | The QM region. The coordinate section's charge and multiplicity are this region's. |
| `ActiveAtoms { ... } end` | Which atoms the optimiser may move; everything else is frozen. Step 2.2 names the QM region, step 2.3 the host, and step 3 has none. |
| `ExtendActiveRegion distance` / `cov_bonds` / `no` | The constrained shell ORCA adds around the active atoms. Leave it at `distance`. |

`%freq`, for the full `OptTS Freq`:

| keyword | what it does |
|---|---|
| `QuasiRRHO true` / `QRRHORefFreq N` | Entropy from a quasi-rigid-rotor-harmonic-oscillator treatment. On by default; the right treatment for a floppy host, and it must be the same at both ends. |
| `DX 0.001` / `Increment 0.001` | The numerical increment (default 0.005 bohr); 0.001 when it can be afforded. |

## The naming rule

Name every job `<tier>/<state>/<n>_<kind>[_<what>][_<moves>]`:

- `<state>` is `rc`, `ts` or `pc`;
- `<kind>` is ORCA's word for the run -- `scan`, `optts`, `opt`, `optts_freq`,
  `opt_freq`, `crest`, `energy`;
- `<moves>` is `_qm` or `_host`, and its absence means all atoms move;
- siblings at one step share the number;
- a coordinate is element plus ORCA's 0-based atom number.

One first round then reads:

```
rc/1_opt_freq
rc/2_energy_dlpno
ts/1_scan_C1-O2
ts/2_optts_qm
ts/3_opt_host
ts/4_optts_freq
ts/5_energy_dlpno
```

The product descent reads `pc/1_opt_from_ts_scan`, `pc/3_opt_freq`,
`pc/4_energy_dlpno`: stage 2 is the CREST host search the descent does not
run, so the branch skips it by design.

After a second round the tree holds the round that produced the TS, including
its host-frozen scan `1_scan_<coord>_qm`; the earlier round goes to the
archive with `_round1` in every name. With host-relax on a minimum, the names
are `1_opt`, `2_crest_host`, `2_opt_c<N>`, `3_opt_freq`,
`4_energy_<method>`.

## Judging the result

- **Count the imaginary modes, then apply the error bar.** The numerical error
  in a frequency may reach 50 cm⁻¹, so a mode inside ±50 cm⁻¹ is noise: say so
  and do not chase it. Exactly one imaginary mode, led by the TS-active atoms,
  is the gate.
- **Do not trust the reaction mode's magnitude.** Across Hessians at almost
  the same geometry it varies several-fold while the atoms stay the same. The
  sign and the character are reproducible; the number is not.
- **Report the host share** from `chemchi freqs --mode`. Above 20 % the mode is
  partly host motion: say what the barrier includes, and do not use `TS_Mode`.
- **Compare the host between TS and RC**, aligned on the host. A large RMSD
  means the two states sit in different host conformations; say so, or hold the
  host at the reactant's conformation and re-quote.
- **Check the sign before quoting a reverse barrier.** A product computed
  above the saddle is not a lower minimum: the two sit in different host
  basins. Report the host RMSD between the PC and the TS (and the RC) and do
  not quote a reverse barrier; the reaction energy is the symptom, the RMSD
  is the diagnosis.
- **Check that the full `OptTS Freq` produced frequencies**: it raises no
  `freq_missing`, and `chemchi freqs` lists the imaginary modes.

## What to report

- **ΔE‡ from the single points.** Quote it first, state the single-point level
  and that only the QM region's method was upgraded.
- **ΔG‡ with the treatment stated**: which modes were excluded, that
  QuasiRRHO was on, and whether both ends were treated the same way.
- The imaginary count and the mode's character, with the ±50 cm⁻¹ caveat.
- The host policy, the host share, and whether the TS was IRC-confirmed.
- Under policy (c), both barriers and the host RMSD between the two TS hosts.

## What not to do

- Do not keep a Hybrid-Hessian result as the answer; it is a starting
  geometry, and its in-job `Freq` never ran.
- Do not use `Recalc_Hess` to rescue a wandering search on a floppy host.
- Do not lower `Trust` expecting to fix an oversized step: check the step size
  first, because the cap is usually far above it.
- Do not report a barrier between a reactant in one host basin and a TS in
  another without saying so.
- Do not skip the step-3 seed check because the search looks converged.
