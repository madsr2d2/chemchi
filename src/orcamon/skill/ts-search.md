# A hard transition-state search

A TS search on a large, floppy system -- a QM/XTB or QM/MM host of a hundred-odd
atoms, a cofactor in a cavity, a macrocycle -- can fail for reasons that have
nothing to do with the chemistry: the full numerical Hessian of the whole system
carries more than one negative eigenvalue, and the eigenvector following spends
its steps minimising numerical noise instead of climbing to the saddle.

This file is the procedure for those cases. It is judgement, not a command:
`orcamon` writes the input, but the choices below are the work.

## Contents

- Symptoms
- Ask the person first
- The pipeline
- The keywords
- Judging the result
- What to report
- What not to do

## Symptoms

- `Hessian has N negative eigenvalues`, N > 1, flickering from cycle to cycle.
- Imaginary modes at -500 to -1800 cm-1 that are not the reaction mode.
- An `OptTS` that plateaus: energy flat, `RMS grad` near tolerance, `MAX step`
  several times over, ending at MaxIter.
- A fresh full Hessian gives a different count *and* a different magnitude for
  the same mode at almost the same geometry.

If the TS mode is local and the surface is well behaved, none of this applies:
use `new-jobs.md` and a plain `OptTS Freq` with a full Hessian.

## Ask the person first

Each wrong answer costs an hour or more. Ask before writing the first input.

| ask | why it matters |
|---|---|
| the **TS-active atoms** | `orcamon view`'s `group` is usually it. These go in `%geom TS_Active_Atoms`. They are the atoms *of the mode* -- donor, acceptor, the transferring atom -- **not** the QM region. |
| the **QM region** | the `%qmmm QMATOMS` list. A different list, usually larger than the TS-active group. Never assume they are the same: name both back to the person, in full. |
| the **level** | `orcamon ls --levels` on the job's folder. If two levels are recent, ask which. Default to the seed job's own level, not a guess. |
| the **seed geometry** | a relaxed-scan maximum, a previous TS, or the frame the person's TUI shows. Say which you used. |
| the **host policy** | may the host relax during the search (the barrier then includes host reorganisation), or is it held at the reactant's conformation (a same-conformer barrier)? These are different numbers; say which you are computing. |
| **TightOpt or normal convergence** | ask only if the write-up needs the label. In one system tight and normal agreed to 0.1 kJ/mol, and tight never met its step criterion in 400 cycles. |
| the **intended endpoints** | the reactant and product minima, so the TS can be verified by IRC and the barrier computed. Without them the result is unverifiable. |

Do not choose the QM region from the TS-active atoms, or the reverse, without
saying so. `orcamon check` reports `qm_parity` and `qm_boundary_cut`; read both.

## The pipeline

1. **TS guess with a Hybrid Hessian.** `OptTS` with
   `%geom Calc_Hess true` and `Hybrid_Hess {...} end` over the **whole QM region**
   (the guest), *not* the TS-active atoms. It converges quickly because the host
   block is model curvature, so the search only has to resolve the chemistry. Its
   job is to produce a geometry -- not a Hessian to keep. Also
   `TS_Active_Atoms {...} end`, `TS_Active_Atoms_Factor 1.5` and `Trust 0.3`
   (positive = the adaptive trust radius; ORCA's default `-0.3` is a fixed one).
   Covering the QM region costs only 3n+1 gradients (52 for 17 atoms), so there
   is nothing to save by narrowing it, and a missed atom means model curvature
   where the mode actually moves.
   `derive SRC --like TEMPLATE --keywords "! ... OptTS TightSCF"` writes it;
   `Hybrid_Hess`, `TS_Active_Atoms`, `Trust` have no flag and are written into
   `%geom` by hand.
2. **Relax the host with the guest frozen.** `Opt` at that geometry with
   `%qmmm ... ActiveAtoms {<the host atoms>} end`. ORCA then holds the QM atoms
   and their boundary shell and moves only the host. This puts the host at a
   genuine minimum, which the Hybrid Hessian could not do, and removes the host
   strain the TS was carrying.
3. **Full `OptTS`, normal convergence, with `Freq` in the same input.** All
   atoms active, a fresh `Calc_Hess true`, no `Hybrid_Hess`, and the same
   `TS_Active_Atoms` and `Trust 0.3`. The search can now minimise the host along
   its own soft modes. Expect the seed Hessian to start with several negatives
   and ORCA to annihilate them over the first ~50 cycles.

### The three atom lists

Three different lists appear in this recipe, and swapping any two spoils the job:

| list | keyword(s) | what it is |
|---|---|---|
| **QM region** | `%qmmm QMAtoms`, and `Hybrid_Hess` | the chemistry. A mode spills onto atoms outside any hand-picked subset of it, so `Hybrid_Hess` takes the whole region. |
| **TS-active atoms** | `%geom TS_Active_Atoms`, `TS_Active_Atoms_Factor` | the atoms of the mode -- donor, acceptor, transferring atom. Used only to widen bond detection when the redundant internals are built. |
| **active atoms** | `%qmmm ActiveAtoms` | which atoms the optimiser may move; everything else is frozen. In step 2 this is the **host**, so the guest cannot move. |

`ActiveAtoms` (what moves) is not `TS_Active_Atoms` (what is detected as bonded)
and neither is the `Hybrid_Hess` list (what is computed exactly). The host atoms
are the complement of the QM region, so their list is derived, not asked for;
the decision to freeze the guest at all is one of the questions above.

One host round is enough. A second round moves the host by another ~0.2 A RMSD
and the energy by ~6 kJ/mol without changing the eigenvalue behaviour -- it is a
conformer/energy decision, not a convergence step.

Timing in one 133-atom QM/XTB system, 8 procs: hybrid 10 min, host relax 4 min,
full `OptTS Freq` 20 + 34 min.

## The keywords

`%geom`, for the TS search:

| keyword | what it does |
|---|---|
| `Hybrid_Hess {atoms} end` | Exact numerical second derivatives only for the listed atoms and their couplings (E/E, E/A); the rest is an Almloef model Hessian. List the **whole QM region**, not the TS-active atoms: 3n+1 gradients is cheap, and a mode moves atoms that a hand-picked list will miss. Never list the host here -- its model curvature is the point. Cheap (3n+1 gradients) and well conditioned on a floppy host -- but it optimises a *modified* PES, so its eigenvalue count is not a statement about the molecule and its Hessian must not be used for thermochemistry. |
| `Calc_Hess true` | A fresh full numerical Hessian at the starting geometry (~3N gradients). |
| `Recalc_Hess N` | Recompute the Hessian every N cycles. Documented, but on a floppy host each recoil re-injects the noisy block; it made things worse, not better. Prefer fewer, cleaner Hessians. |
| `TS_Active_Atoms {atoms} end` | Widens the bond-detection cutoff for these atoms and their neighbours when the redundant internals are built, so a forming bond longer than ~1.7 A (e.g. 2.1 A C-O) becomes a coordinate instead of a non-bonded contact. Costs nothing; changes no energy. |
| `TS_Active_Atoms_Factor 1.5` | By how much that cutoff is increased (default 1.5). Raise it if the forming bond is longer. |
| `TS_Mode {B i j}` / `{A i j k}` / `{D i j k l}` / `{M n}` | Follow a given internal coordinate or mode number instead of the lowest eigenvalue. |
| `Trust 0.3` | Adaptive trust radius (bohr), starting at 0.3. Positive = update; negative = fixed (ORCA's default is -0.3). Damps overshoot early. It caps the step, so it only matters when a step would exceed it -- it does **not** fix a step that is already small and oscillating. |
| `modify_internal { ... A }` / `{ ... R }` | Add or remove one redundant internal coordinate explicitly -- the fallback when `TS_Active_Atoms` still leaves the forming bond out, or to remove a coordinate that will not settle. |
| `Hess_Internal {B i j C} XYZ1 ... XYZ2 ...` | Exact second derivative of one scanned coordinate from the two scan frames either side of the maximum (no re-scan). One coordinate only, so it cannot describe a delocalised relay. |
| `HESS_Modification Shift_Diag` / `EV_Reverse` | How ORCA repairs a Hessian with more than one negative eigenvalue: shift, or reverse, the diagonal. `Shift_Diag` is the default. |

`%qmmm`, for the regions:

| keyword | what it does |
|---|---|
| `QMAtoms { ... } end` | The QM region. The coordinate section's charge/multiplicity are this region's. |
| `ActiveAtoms { ... } end` | Which atoms the optimiser may move. Everything else is frozen. This is what "freeze the guest, relax the host" means -- it is unrelated to `TS_Active_Atoms`. |
| `ExtendActiveRegion distance` / `cov_bonds` / `no` | The constrained shell ORCA adds around the active atoms. The manual requires it for smooth convergence in internals; leave it at `distance`. |
| `OptRegion_FixedAtoms { ... } end` | Pins that shell. Needed when a Hessian from one run is reused in another, because the shell is re-derived per run and the Hessian then does not fit. |

`%freq`, for thermochemistry:

| keyword | what it does |
|---|---|
| `QuasiRRHO true` / `QRRHORefFreq N` | Entropy from a quasi-rigid-rotor-harmonic-oscillator treatment. On by default; the right treatment for a floppy host, and it must be the same at both ends. |
| `DX 0.001` / `Increment 0.001` | The numerical increment (default 0.005 bohr). The manual suggests 0.001 when it can be afforded, for very anharmonic modes. |
| `Partial_Hess {frozen atoms} end` | A partial Hessian with those atoms frozen -- the cheap way to look at one subspace (e.g. the host) instead of the whole system. |

## Judging the result

- **Count the imaginary modes, then apply the error bar.** The manual states the
  numerical error in frequencies may reach 50 cm-1. A mode at -3 or -22 cm-1 is
  therefore not a saddle direction; do not chase it, and do not report it as one.
  Say so plainly: "one imaginary mode; two further modes within the numerical
  error".
- **Do not trust the reaction mode's magnitude.** Across several Hessians at
  almost the same geometry it varied by a factor of seven (-126, -140, -875,
  -951 cm-1) while the *atoms* stayed the same. The sign and the character are
  reproducible; the number is not. Report the character and the barrier, not a
  rate constant.
- **Compare host RMSD between TS and reactant**, aligned on the host. If it is
  large (> ~0.5 A), the two states sit in different host conformations and the
  barrier crosses a conformational change -- say so, or hold the host at the
  reactant's conformation and re-quote.
- **Check that a Freq in an `OptTS Freq` job actually ran.** With `Hybrid_Hess`
  in `%geom`, ORCA prints `IR spectrum ... YES` in PROPERTIES and then no
  `VIBRATIONAL FREQUENCIES` block. A separate `Freq` at the same geometry works.

## What to report

- **ΔE‡ from electronic energies.** It needs no partition function,
  so it is the number that survives every Hessian problem above. Quote it first.
- **ΔG‡ with the treatment stated**: which modes were excluded, that
  QuasiRRHO was on, and whether both ends were treated the same way.
- The mode: character and the imaginary count, with the error-bar caveat.
- Whether the two ends are in the same host conformer, and whether the TS was
  verified by IRC.

## What not to do

- Do not keep a `Hybrid_Hess` result as the answer. It is a starting geometry.
- Do not use `Recalc_Hess` to rescue a wandering search on a floppy host.
- Do not lower `Trust` expecting to fix an oversized step: check the step size
  first, because the cap is usually far above it.
- Do not compare a TightOpt result with a normal-convergence one and call the
  difference chemistry; in one system they agreed to 0.07 kJ/mol.
- Do not report a barrier between a reactant in one host basin and a TS in
  another without saying so.
