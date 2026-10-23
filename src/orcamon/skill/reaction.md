# A reaction from two partners

## Contents

- The workflow
- Agree the partners
- Level, solvent, charge and multiplicity
- Consent
- Conformers
- Host and guest
- Dock
- Optimise the encounter complex
- Coarse scan
- Fine scan
- TS search
- NEB-TS fallback
- Hand-off
- Report
- Where it lands

## The workflow

Turn two partners into a checked transition state (TS): agree the structures,
pick the reacting atom on each, search their conformers, dock the guest onto
the host, take ORCA's docked complex as the **Encounter complex (EC)**,
optimise it at the project level, find the barrier's maximum with a coarse
then a fine scan, and search the TS from the fine maximum. The checked TS is
then handed to `barrier.md`, which owns the IRC, the endpoint complexes and
the barrier itself.

Every question here is the person's: which structures, which atoms, the level,
charge and multiplicity, and the one consent for the whole run. Ask each
through the ask-user widget, with options and your recommendation. Nothing is
written or run until the person consents.

The reaction coordinate is one atom on each partner -- an intermolecular
contact that forms. A reaction whose coordinate is a bond inside one partner
is out of scope: say so and stop.

## Agree the partners

Resolve each name the person gives to a job in the root: a finished
optimisation, or a CREST job. When no job matches, ask the person for a
structure file and make the job with `orcamon new FILE --charge C --mult M
--draft DIR`; write no coordinates yourself.

Show each partner in the person's TUI with `orcamon focus`, one at a time.
The person picks the reacting atom with `s`; read it with `orcamon view`,
which gives the 0-based atom number, the atom's element and the picked
geometry. Record PARTNER_A's pick before focusing PARTNER_B, because a job
switch clears the picks, and re-show A's pick with `orcamon focus --atoms`
so the person can confirm it survived the switch.

When `orcamon view` exits 2 there is no TUI: ask the person for the atom
numbers in words and use their answer. When a partner has more than one
plausible pick, ask which one. Keep the pair: ATOM_I on PARTNER_A and
ATOM_J on PARTNER_B.

## Level, solvent, charge and multiplicity

Read the project's own levels with `orcamon ls --levels` and propose the
newest level and its solvent. The total charge is the sum of the partners'
charges; the multiplicity is a singlet unless the person names a radical.

Ask one question that confirms the level, the solvent, the charge and the
multiplicity together, with your proposal first.

## Consent

Ask once, before any job is written or started, and name every job and path
with a rough cost: both CREST searches, the docking job written with `orcamon
dock`, the EC optimisation, the coarse and the fine scan, `OptTS Freq`, the
IRC, and both endpoint `Opt Freq` jobs. The same question asks for the IRC
step count, recommending 20.

A yes covers exactly that list. Any deviation -- a wider fine window, the
NEB-TS fallback with its scan-end optimisations -- is a new question with its
own cost.

## Conformers

Every draft path below is inside the reaction folder (see Where it lands). A
writer makes its draft folder only inside one that exists, so before the first
draft make the folder and its two parents in the root, `mkdir -p
PARTNER_A-PARTNER_B/crest PARTNER_A-PARTNER_B/scan`, and run the commands
below from inside `PARTNER_A-PARTNER_B`.

Search each partner's conformers at GFN2 with the project solvent:
`orcamon derive --crest imtd-gc --method gfn2 --solvent SOLVENT --draft
crest/PARTNER` for each. Start each with `orcamon run` and follow it with
`orcamon wait`. `orcamon energies` then gives the conformers; conformer 1 is
the lowest.

## Host and guest

The partner whose conformer ensemble has more conformers is the guest; on a
tie, the one with more atoms. Say which is which in your next message; this is
not a question. The guest's points are its lowest three conformers, or all of
them when it has fewer.

## Dock

Write the docking job with `orcamon dock HOST GUEST --host-atom ATOM_I
--guest-atom ATOM_J --guest-points 1,2,3 --solvent SOLVENT --draft ec`, each
atom in its own partner's numbering. Start it with `orcamon run` and wait.

The EC is the complex ORCA reports as its lowest-energy structure: the point
`orcamon energies` marks as `job.docker.xyz`. `orcamon measure ec --point N
EC_I EC_J` gives the picked pair's distance in it; the EC atom numbers are
the ones `orcamon dock` printed and wrote into the draft's Note. Report the
point, its energy, its interaction energy -- which includes the bias, so it is
not the unbiased binding energy -- and that distance in your next message.
Do not stop for an EC confirmation.

## Optimise the encounter complex

Write a project-level `Opt` from the EC with `orcamon derive ec --point N
--keywords`, into `ec/opt`, and run and wait for it. Compare the optimised EC
with the docked pose using `orcamon compare`.

## Coarse scan

Write a relaxed scan of the picked pair's distance with `orcamon derive ec/opt
--scan-distance EC_I EC_J END 16 --keywords`: a GFN2 `Opt` with the project
solvent as ALPB, into `scan/coarse`. END is the sum of the two atoms' covalent
radii (Cordero, as `orcamon connectivity` uses them); the start is the
optimised EC's own distance.

Run it, wait, and read `orcamon energies`. Show the profile in the person's
TUI with `orcamon focus scan/coarse` so they can sanity-check its shape. A
maximum at the first point (no barrier at GFN2) or at the last (still climbing
at the bond length) is a stop-and-ask, not a TS guess: report the profile and
ask how to continue.

## Fine scan

The window is the coarse maximum's distance plus and minus half an angstrom,
clipped to the coarse scan's range. Write the fine scan with `orcamon derive
scan/coarse --step K --scan-from START --scan-distance EC_I EC_J END 17
--keywords`: a project-level `Opt` into `scan/fine`, where K is the coarse
step nearest START, START is the window's long end and END its short end.

Run it, wait, and read the maximum. Show its profile with `orcamon focus
scan/fine` before the TS search, so the person sees the shape the TS guess
comes from. When the maximum sits on the window's edge, widen that side by
half an angstrom, still clipped to the coarse range, and re-ask with the cost
before running the wider scan.

## TS search

Write a project-level `OptTS Freq` from the fine maximum with `orcamon derive
scan/fine --step N --keywords`, into `ts`, then add `%geom TS_Active_Atoms
{EC_I EC_J} end` and `Calc_Hess true` to the draft, as `ts-multilevel.md` does
for `%geom` options that have no flag. Start it and wait.

For a **multilayer** system this single `OptTS` is not the procedure: offer
`ts-multilevel.md` at this step, which takes the whole chain from the xtb
endpoints through its one round and the full `OptTS Freq`. Offer it; this
file does not start it.

Gate the result: exactly one imaginary mode, one negative eigenvalue in the
Hessian, and the mode is the picked pair's motion. Show the mode animated with
`orcamon focus --mode`. A TS that fails any of the three is not handed on.

## NEB-TS fallback

When `OptTS` fails, does not converge to one imaginary mode, or its mode is
not the picked pair's motion, ask before the fallback, naming its jobs and
cost. It writes:

- `scan/start-opt` and `scan/end-opt`: a project-level `Opt` from the fine
  scan's first and last steps (`orcamon derive scan/fine --step 1` and
  `--step 17`). They are the NEB-TS endpoints, not RC and PC.
- the guess: `orcamon geom scan/fine --step N > scan/fine-max.xyz`, the fine
  maximum.
- `orcamon derive scan/start-opt --neb-ts scan/end-opt --neb-images 8
  --neb-ts-guess scan/fine-max.xyz --keywords`, a project-level `NEB-TS Freq`
  into `ts/neb`. `Freq` on the NEB-TS line computes the TS Hessian, so no
  separate frequency job is written.

Run it and wait. The same gate as the TS search applies. The TS handed on is
whichever job passed the gate: `ts` or `ts/neb`.

## Hand-off

Follow `barrier.md` from the TS that passed the gate, with the path (IRC
first) and the step count already answered and the IRC and endpoint
optimisations already consented by this workflow. It writes `irc/`, `RC/` and
`PC/` under that TS folder, as it always does.

At its endpoint gate, also compare each endpoint with `ec/opt` (and with the
scan ends when the fallback made them), and say whether the optimised EC is
the IRC's reactant-side minimum.

## Report

Give the coarse and fine profiles, the EC point and its energies, the TS
imaginary count and mode, both IRC endpoints, whether the optimised EC is the
IRC minimum, and the job paths. If the IRC reaches a different minimum from
the optimised EC, say so: the barrier is from the IRC minimum, and the
optimised EC is a separate well.

## Where it lands

```
<root>/PARTNER_A-PARTNER_B/
  crest/PARTNER_A/  crest/PARTNER_B/
  ec/               the docking job
  ec/opt/           the optimised EC
  scan/coarse/
  scan/fine/
  scan/start-opt/   fallback only
  scan/end-opt/     fallback only
  scan/fine-max.xyz fallback only
  ts/               OptTS Freq
  ts/neb/           NEB-TS Freq, fallback only
  <TS>/irc/  <TS>/RC/  <TS>/PC/  <TS>/sp/ …   written by barrier.md
```

Each draft carries a Note saying what it is and a Provenance line naming the
job it came from, so the lineage survives.
