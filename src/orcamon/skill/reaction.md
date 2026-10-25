# A reaction from two partners

## Contents

- The workflow
- Present the partners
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

Turn two partners into a checked transition state (TS): confirm the molecules
and the reacting pair, search their conformers, dock the guest onto the host,
take ORCA's docked complex as the **Encounter complex (EC)**, optimise it at
the project level, find the barrier's maximum with a coarse then a fine scan,
and search the TS from the fine maximum. The checked TS is then handed to
`barrier.md`, which owns the IRC, the endpoint complexes and the barrier
itself.

Every question here is the person's: the molecules and the pair, the level,
charge and multiplicity, and the one consent for the whole run. The agent
proposes the structures and the pair; the person confirms them. Ask each
through the ask-user widget, with options and your recommendation. Nothing is
written or run until the person consents.

The reaction coordinate is one atom on each partner -- an intermolecular
contact that forms. A reaction whose coordinate is a bond inside one partner
is out of scope: say so and stop.

## Present the partners

This step has two purposes: to confirm the molecules and to choose the **reacting pair**. It takes two turns, a show and a proposal, with nothing run between them: no `ls`, no `connectivity`, no reading back what you wrote. The structures only need to be recognisable; the conformer search comes later. Do not guess the product: the IRC from the TS shows what the reaction makes.

**Turn 1: show.** Write each partner's SMILES yourself, one molecule each, with no atom-map numbers. The SMILES is where your choices live: the protonation state at the project's conditions, the tautomer, and the stereochemistry the person named or the common form. Use a job in the root instead only when the person points at one. Then run one command line: `mkdir -p PARTNER_A-PARTNER_B/partners && cd PARTNER_A-PARTNER_B && orcamon new --smiles 'SMILES_A' --no-focus --draft partners/PARTNER_A && orcamon new --smiles 'SMILES_B' --no-focus --draft partners/PARTNER_B && orcamon sites partners/PARTNER_A && orcamon sites partners/PARTNER_B; orcamon focus partners/PARTNER_A --beside partners/PARTNER_B`. `orcamon focus` comes last, after a `;`, so the sites are listed even when there is no TUI. Run every later command from inside `PARTNER_A-PARTNER_B`. A draft is never overwritten: when one command in the line fails, fix it and run the line again from that command on. A replaced partner goes into a new folder, such as `partners/PARTNER_A-2`.

`orcamon new` embeds the SMILES with RDKit, cleans it with MMFF, and takes the charge and multiplicity from it. It refuses an unassigned stereocentre; assign one and say which. When it reports another tautomer, remember that RDKit's canonical tautomer is a convention, not a stability prediction. Keep yours unless the chemistry says otherwise, and say why in your next message. Do the same when the multiplicity is not the one you meant. Never write coordinates yourself. A partner a SMILES describes badly, such as a metal complex or a macrocycle whose ring shape matters, comes from a structure file the person gives, with `orcamon new FILE --charge C --mult M --draft partners/PARTNER`.

These two drafts are the only files written before consent, and they are never run; the next step starts from them. `orcamon sites`'s xtb calculation is analysis, not a job.

**Turn 2: propose the pair.** The reacting pair is ATOM_I on PARTNER_A and ATOM_J on PARTNER_B, the two atoms whose distance closes as the new bond forms. Choose them from the candidates `orcamon sites` listed; take the numbers from that list and never count atoms. Pair a donor role on one partner with an acceptor role on the other. Name the reaction class, then take the pair it implies:

| Reaction class | ATOM on the donor side | ATOM on the acceptor side |
|---|---|---|
| Nucleophilic substitution (SN2) | nucleophile | the C bearing the leaving group |
| Addition to a carbonyl or imine | nucleophile | the carbonyl or imine C |
| Conjugate (Michael) addition | nucleophile | the β-C |
| Aromatic substitution (SNAr) | nucleophile | the ring C bearing the leaving group |
| Epoxide opening | nucleophile | the less hindered epoxide C |
| O-transfer to an alkene, amine, sulfide or phosphine | the alkene C, N, S or P | the transferred O |
| C–H oxidation, hydride or H-atom transfer | the transferred H | the atom that receives it |
| Proton transfer | the acidic H | the base's lone-pair atom |
| Cycloaddition | one of the two forming bonds: the one whose atoms have the larger indices | |

Within a role, prefer the higher-ranked candidate: the ranks follow the Fukui index that fits the role. When the chemistry disagrees with the ranks, as it can where a heteroatom dominates the indices, follow the chemistry and say why. For a partner that is an existing job, `orcamon sites` lists its candidates the same way.

Show the pair with `orcamon focus partners/PARTNER_A --beside partners/PARTNER_B --atoms ATOM_I --beside-atoms ATOM_J`. It turns the two picked atoms to face each other, each numbered in its own molecule. In the same turn, ask one question, with the reaction class and your reason for the pair in one line. The options are:

- both molecules and the pair are right (recommended);
- different atoms: the person clicks them in the pane, or types them at `s` as `a3 b5`, and `orcamon view` then gives each with its job;
- PARTNER_A is the wrong molecule;
- PARTNER_B is the wrong molecule.

For a wrong molecule, ask what it should be, write its new SMILES into a new folder, and run turn 1 again for it.

When `orcamon focus` exits 2 there is no TUI. Give each partner's SMILES and the proposed atoms with their elements, roles and bonded neighbours, and ask the same question in words.

The pair is one atom per partner. A reaction whose coordinate is a bond inside one partner is out of scope: say so and stop.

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
  partners/PARTNER_A/  partners/PARTNER_B/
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
