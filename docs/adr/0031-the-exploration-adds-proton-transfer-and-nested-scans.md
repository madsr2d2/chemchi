# The exploration adds Proton-transfer and Nested scans

## Status

Superseded in part by ADR 0064: the scan kinds it adds are replaced by Coordinate grids.

Accepted. Amends ADR 0024's scans: a detected proton-transfer Candidate gets
Proton-transfer scans instead of a Concerted scan, and a Nested scan is the
fallback for a concerted Candidate with at least two changed heavy-atom bonds.
ADR 0024 still governs the route, both OptTS stages, the gate, the merge and
the IRC. The Proton-transfer scan is allowed for a charged Candidate; the
Nested scan keeps ADR 0024's charge-free rule, with `--charged-concerted`.

## Context

A concerted proton transfer is the classic hydration-type coordinate: a
heavy-atom bond forms while a proton moves from its donor to its acceptor. The
Concerted scan moves every changed distance linearly, so the coupled proton
transfer is asynchronous. Its highest frame has the proton already on the
acceptor while the forming heavy bond is still long, or the reverse. That
frame is not the intended saddle. The One-bond scans cannot rescue it: the
heavy-atom scan leaves the proton on the donor, and the proton scan leaves the
heavy bond long.

On a model of a host system with its reagent in water, the c9 addition
Candidate resolved to a heavy bond formed, a proton transfer formed and the
donor bond broken. Its linear Concerted scan topped out with the proton
already on the acceptor and the heavy bond still long. Both OptTS stages
started from that frame and the Candidate ended `gate failed` or `another
reaction`. The only saddle for the addition in the table came from c1's
cleavage path, at a barrier far above the ceiling, from the wrong mechanism.

A prototype held the heavy bond at a fixed separation and scanned the proton.
It found an interior maximum with the proton between donor and acceptor and the
heavy bond at its held separation; OptTS converged in 19 cycles with one
imaginary mode, a verified saddle; the IRC's minimised ends were the reactant
and the adduct, and `changes` matched c9. The barrier was far lower than the
wrong mechanism's, at GFN2/ALPB(water). The c9 heavy One-bond scan already
holds the geometry for that hold: its frame at that separation has the proton
still on the donor.

The plan-count consent is the only consent before ORCA starts, so the new work
must appear there, including an upper bound for the fallback.

## Decision

- **Detection.** A Candidate is a proton-transfer Candidate when its
  Bond-change set has a broken bond to H and a formed bond from the same H,
  plus at least one changed heavy-atom bond. The transferred H and the heavy
  bond are the driver.

- **Proton-transfer scan.** It replaces the linear Concerted scan for that
  Candidate; the One-bond scans are kept, including the formed H-acceptor
  scan. There is one scan per transferring H, per pose, per held separation.
  Up to three holds are tried: the covalent sum plus 0.3, 0.5 and 0.7 A. For
  each H, the held heavy bond is the forming heavy bond that shares an atom
  with the H's donor or acceptor, the largest pose-to-target change on a tie;
  a set with no forming heavy bond holds the changed heavy bond with the
  largest change.

- **Held geometry.** The held coordinate is a `mode=concerted` scan line with
  start = end; the proton coordinate is start -> end. A held value only in
  `$constrain` does not hold (measured: 2.8 A fell to 1.5 A), so the held
  coordinate must be in `$scan`. The constraint block declares both
  coordinates. The geometry is the nearest frame of the heavy bond's One-bond
  scan that still shows the pose's species: the only bond change from the pose
  is the held bond, and a Proton-transfer frame still has the transferring H
  on its donor. `$constrain auto` then names the frame's own separation and
  the proton starts on the donor. When the nearest frame has reacted, or no
  frame is near a hold, the pose is used -- a failed frame is not replaced by
  the next-nearest, which lies on the same reacted path -- and the held
  constraint value is the held separation in Bohr, not its Angstrom number.
  A held frame the guard refused is named in the run's notes and marked in the
  scan's folder, so `--status` reports the fallback without rerunning the
  tier. The route phases the scans: one-bond and Concerted scans first, then
  the Proton-transfer scans that read their frames.

- **TS guess.** The highest interior frame of the Proton-transfer scan. A
  profile highest at an end gives no guess. The existing TS-active OptTS,
  full OptTS, gate, merge and IRC follow unchanged.

- **Nested fallback.** After the first pass, a Candidate with at least two
  changed heavy-atom bonds whose reaction is not a verified saddle of its own
  set -- the existing hit, reverse and merge included -- gets one Nested scan
  per pose and held separation, up to three holds. The changed heavy-atom
  bonds are ranked by: its One-bond scan had no interior peak; its One-bond
  scan ended highest above its own start; its largest pose-to-target change.
  The top bond is held, the second is scanned, the rest relax; bonds to H are
  excluded. The held frame is the top bond's One-bond peak frame when it has
  one, else the nearest nominal hold. It runs once, in the same `--ts` after
  the first pass's IRCs, with no recursion and no fallback under `--no-irc`.

- **Plan and consent.** The plan is schema 5. It prints the planned scans by
  kind and `nested: up to N extra scans (3 per Candidate shortlisted pose) if
  the first pass has no hit`, with `nested_bound` in `plan.json`. The nested
  scans are not in `scans`; they are derived at `--ts` time, so `new scans`
  counts only one-bond, Concerted and Proton-transfer work. The bound is a
  hard cap, and no new consent is asked beyond the plan count. A schema-4
  plan stops `--ts` with "rerun --plan" so the new counts and bound are shown
  before ORCA starts.

- **Reporting.** `--status` reads `proton-transfer scan waiting` when every
  unfinished scan of the Candidate is a Proton-transfer scan, and `nested scan
  waiting` after a first pass with no hit and a pending Nested scan;
  `scans waiting`, `running` and `stopped` keep precedence. The saddle table
  gains a `scan` column (`one-bond`, `concerted`, `proton-transfer`,
  `nested`), and the seed-set line names the kind. New scan folders are
  `p<pose>-proton-<digest>` and `p<pose>-nested-<digest>`, the digest over the
  full spec; the one-bond and Concerted names are unchanged.

- **Display.** `show` and `energies` label a scan from the program's own
  `RELAXED SCAN` line, read the profile from `xtbscan.log`, show step i/N and
  the profile, and do not show the job.out optimisation cycles. A one-parameter
  scan shows the scanned distance from each frame; a multi-parameter scan shows
  step and energy.

- **Resume.** A finished scan is skipped; a failed or stopped scan retries on
  the next `--ts`. A failed or stopped Nested scan reuses its folder.

## Why

The linear path is the failure: it makes the proton and the heavy bond arrive
together when the chemistry does not. Holding the heavy bond at the near-TS
separation and moving only the proton gives an interior maximum at the
coordinate that matters, and hands the existing verification the same kind of
guess it already handles. The measured c9 saddle is the proof that the
coordinate, not the OptTS policy, was the defect.

The held frame is used because it is already a relaxed geometry at that
separation and because `auto` then names the right distance. The nominal holds
and the Bohr fallback keep the scan available when the One-bond scan has no
frame. The same hold rule serves the Proton-transfer scan and the Nested
fallback, so the plan, the code and the glossary do not drift.

The Nested fallback is one held bond and one scanned bond, not a grid: it is
the smallest search that can break the asynchrony of a heavy-atom step, and it
runs only where the first pass failed, so the cost follows the failures. The
plan's bound is the worst case the person consents to before ORCA starts.

## Considered options

- **Keep the linear Concerted scan beside the Proton-transfer scan.** Rejected.
  It spends both OptTS stages and an IRC on the guess the change exists to
  replace, and the c9 evidence says that guess is the wrong geometry.
- **Synthesise the held geometry by moving an atom.** Rejected. The One-bond
  scan already produces a relaxed frame at the held separation, and moving one
  atom distorts a one-molecule or host geometry in a way the scan then has to
  undo.
- **Write the held Angstrom value into `$constrain`.** Rejected. xtb reads a
  constraint distance in Bohr; the value would be the 1 A collapse the issue
  names. Use `auto` on the frame or the correct Bohr value.
- **Run the fallback in a later `--ts`.** Rejected. The person would have to
  know to rerun the tier, and the "waiting on a Nested scan" state would be
  the only evidence. The same-run second phase keeps the answer in one command
  and still resumes after a stop.
- **Give c9 a Nested scan.** Rejected. c9 has one changed heavy bond, so the
  Nested scan could only hold the proton and scan the heavy bond, the reverse
  of the Proton-transfer scan. The fallback needs two changed heavy bonds.
- **A full two-dimensional grid, NEB/CI-NEB or a product-guided path.**
  Rejected as out of scope. The issue is the scan class, not a new route.
- **A new consent for the fallback.** Rejected. The plan bound is the consent;
  a second approval inside the run would be a new gate the route has never had.

## Consequences

- The plan's scan count grows on a proton-rich pair and drops the linear
  Concerted scans there. On the measured folder the live 25-scan plan's six
  proton-Candidate poses add up to 18 Proton-transfer scans and drop six
  Concerted scans, so the plan is at most 37 scans (17 one-bond, 2 Concerted,
  18 Proton-transfer) with a nested bound of 6. A hold with no nearby frame
  is taken from the pose with its separation in Bohr, as the Decision says,
  so a missing frame does not reduce the count.
- `plan.json` moves to schema 5. A schema-4 plan is not read; `--ts` asks for
  `--plan`. A cut run resumes once it has a schema-5 plan.
- The route table, `--status`, `show`, `energies` and the seed set gain the
  new names; existing one-bond and Concerted folder names and rows do not
  change.
- A proton Candidate with one heavy bond that still misses reads its existing
  stage (`no peak`, `gate failed`, `another reaction`) and the route's Known
  limits names the linear-interpolation limitation.
- The measured c9 case is the regression fixture: a stand-in xtb returns an
  interior proton peak, a stand-in ORCA returns one imaginary mode and IRC ends
  matching c9, and the route must find the c9 reaction. The fallback fixture
  starts from a verified saddle of another reaction and shows the Nested scan
  moving the Candidate to its own reaction or a clear no-hit.
