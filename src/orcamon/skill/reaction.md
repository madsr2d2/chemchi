# A reaction from two partners

## Contents

- The workflow
- The Bond-change set
- Present the partners
- The question between the steps
- Cores and the TUI
- Conformers
- Host and guest, and docking
- The chain, per EC
- Run rules
- No stable product, and barrierless
- Report
- Where it lands

## The workflow

Explore the potential energy surface between two partners at GFN2-xTB, with
ALPB solvation throughout, and end with a **Seed set**: for each distinct
transition state (TS), its optimised encounter complex, the TS and its
reactant and product complexes, all at that level. A Seed set is a set of
starting geometries for a later refinement, never a result: no DFT job runs
here, and every barrier quoted from this workflow is exploratory GFN2-xTB.
Refinement starts afterwards, from the routes the report names.

Confirm the molecules and the Bond-change set, search each flexible partner's
conformers, dock the guest onto the host, and take ORCA's docked complex as
the **Encounter complex (EC)**. Follow up to three encounter complexes
concurrently through the set's chain: the optimisation, the Aligned EC, the
Target complex, the NEB-TS, the gate, the IRC and endpoints, merge duplicate
TSs, and report the distinct ones. When the Target complex reverts to S, or
the NEB-TS fails, its TS fails the gate or its IRC is another reaction, the
push's highest interior step is the fallback TS's guess; a Target complex that
reverts to another minimum is still the NEB-TS's product end.

Every question here is the person's. The agent proposes the structures and the set; the person confirms them. Ask each through the ask-user widget, with
options and your recommendation. Nothing is written or run until the person
consents.

The reaction coordinate is the **Bond-change set**: every bond the step forms
or breaks, between the partners or within either. The **Reacting pair** is its
first bond formed between the partners; docking brings those two atoms
together. There is no second path: a one-bond step is a set of size one.

## The Bond-change set

A step is a **Bond-change set**: every bond it forms or breaks, between the
partners or within either, named on the partners' own atoms. Each change is
two partner atoms with their symmetry classes and a kind, formed or broken;
the **Reacting pair** is the bond formed between the partners that involves
no hydrogen, and a bond to H only when every bond formed between the partners
has one. `orcamon propose partners/PARTNER_A partners/PARTNER_B --mapped
REACTION` writes the set as `set.json` in the reaction folder (`--out FILE`
names another file) and prints it as the confirmation question shows it: one
line per change, each atom with its partner letter, its number and its
element, the Reacting pair marked, then the set's source. `--mapped` takes an
atom-mapped reaction SMILES, both sides' atoms mapped, and reads the reactant
molecules onto the partners by graph isomorphism, in whichever order they are
written. It refuses a reaction whose reactant side is not two molecules, a
molecule that matches neither partner, and one that forms no bond between the
partners.

The file carries its own `schema`, and a reader refuses a schema it does not
know: a changed key set bumps it. Only orcamon writes a set; never write one
by hand.

The chain's constrained jobs are ordinary `derive` drafts. After the
optimised EC, `orcamon propose --resolve ec-G/opt --out ec-G/set.json` writes
the set in that EC's numbering. `--stage aligned` holds every bond the set
forms between the partners at its covalent sum plus 1.2 A, and `--push K/N
--push-start START` writes step K of N toward a stage: every bond the stage
holds at `start + (target - start) * K/N`, its `start` measured in START. Six
steps approach the aligned distances from the optimised EC,
`orcamon derive ec-G/opt --from-set ec-G/set.json --stage aligned --push 1/6 --push-start ec-G/opt --no-focus --draft ec-G/align/s1`
for the first, the sixth drafted as `ec-G/aligned-constrained`, and
`orcamon derive ec-G/aligned-constrained --like ec-G/opt --no-focus --draft ec-G/aligned`
is the free optimisation that gives the **Aligned EC**. One jump to the
aligned distances can wedge an atom of one partner between the forming pair
and leave the constrained job far above the EC; the steps let the partners
turn as they close. `--stage target` holds every formed bond at its covalent
sum and every broken bond at 1.6 times its own, and six steps of the
**push** walk the set from S to the targets,
`orcamon derive S --from-set ec-G/set.json --stage target --push 1/6 --push-start S --no-focus --draft ec-G/push/s1`
for the first, and `orcamon derive ec-G/push/s6 --like ec-G/opt --no-focus --draft ec-G/target`
is the free optimisation that gives the **Target complex**. `--constrain I J
VALUE` is one distance of your own, repeatable; it is exclusive with the scan,
IRC, NEB-TS and single-point flags. The covalent sum is the two elements' Cordero radii, the table
`orcamon connectivity` reads. A constrained job and its free job are
siblings (`aligned-constrained` and `aligned`), because `derive` never writes
a draft into an existing directory.

`orcamon changes A B --against SET` is the set's check in the chain: it
reports the bonds two geometries of one system form and break, in A's
numbering, and with `--against` whether they are the set's reaction, up to
symmetry -- `match: the planned reaction`, or `mismatch: another reaction`
with the bonds it saw instead. Without `--against` it is a plain comparison
of two geometries. The chain uses it three times: after the Aligned EC (a
match is barrierless, product reached), after the Target complex (a mismatch
is a reverted Target; without `--against`, no bond listed is a revert to S),
and between the IRC's RC and PC (a match is the planned reaction).

## Present the partners

This step has two purposes: to confirm the molecules and to choose the **reacting pair**. It takes two turns, a show and a proposal, with nothing run between them: no `ls`, no `connectivity`, no reading back what you wrote. The structures only need to be recognisable; the conformer search comes later. Do not guess the product: the IRC from the TS shows what the reaction makes.

**Turn 1: show.** Write each partner's SMILES yourself, one molecule each, with no atom-map numbers. The SMILES is where your choices live: the protonation state at the project's conditions, the tautomer, and the stereochemistry the person named or the common form. Use a job in the root instead only when the person points at one. Then run one command line: `mkdir -p PARTNER_A-PARTNER_B/partners && cd PARTNER_A-PARTNER_B && orcamon new --smiles 'SMILES_A' --no-focus --draft partners/PARTNER_A && orcamon new --smiles 'SMILES_B' --no-focus --draft partners/PARTNER_B && orcamon sites partners/PARTNER_A && orcamon sites partners/PARTNER_B; orcamon focus partners/PARTNER_A --beside partners/PARTNER_B`. `orcamon focus` comes last, after a `;`, so the sites are listed even when there is no TUI. Run every later command from inside `PARTNER_A-PARTNER_B`. A draft is never overwritten: when one command in the line fails, fix it and run the line again from that command on. A replaced partner goes into a new folder, such as `partners/PARTNER_A-2`.

`orcamon new` embeds the SMILES with RDKit, cleans it with MMFF, and takes the charge and multiplicity from it. It refuses an unassigned stereocentre; assign one and say which. When it reports another tautomer, remember that RDKit's canonical tautomer is a convention, not a stability prediction. Keep yours unless the chemistry says otherwise, and say why in your next message. Do the same when the multiplicity is not the one you meant. Never write coordinates yourself. A partner a SMILES describes badly, such as a metal complex or a macrocycle whose ring shape matters, comes from a structure file the person gives, with `orcamon new FILE --charge C --mult M --draft partners/PARTNER`.

These two drafts are the only files written before consent, and they are never run; the next step starts from them. `orcamon sites`'s xtb calculation is analysis, not a job.

**Turn 2: propose the class and the pair.** The reacting pair is ATOM_I on PARTNER_A and ATOM_J on PARTNER_B, the two atoms whose distance closes as the new bond forms. Choose them from the candidates `orcamon sites` listed; take the numbers from that list and never count atoms. Pair a donor role on one partner with an acceptor role on the other, and name the reaction class that pair implies:

| `--class` | The pair, in this order | The set it expands to |
|---|---|---|
| `addition` | nucleophile, the carbonyl or imine C, or the β-C of a C=C conjugated to C=O, C=N, C≡N or NO₂ | forms Nu–C |
| `addition-xh` | a neutral nucleophile carrying an H (O, N or S), the carbonyl or imine C | forms Nu–C, forms H–X (X the C's doubly bonded O or N), breaks Nu–H |
| `substitution` | nucleophile, the C bearing the leaving group (SN2, SNAr, epoxide opening) | forms Nu–C, breaks C–L |
| `o-transfer` | the receiving N, S or P, the transferred O | forms X–O, breaks O–Y (Y the O's other heavy neighbour) |
| `epoxidation` | one alkene C, the transferred O | forms C1–O, forms C2–O (C2 the C doubly bonded to C1), breaks O–Y |
| `h-transfer` | the transferred H, the atom that receives it (hydride, H atom or proton) | forms H–Acc, breaks H–Don (Don the H's neighbour) |
| `cycloaddition-4-2` | a diene terminus, a dienophile atom | forms both bonds: the dienophile's multiply bonded partner atom with the diene's other terminus (three bonds along the conjugated chain) |
| `cycloaddition-3-2` | a 1,3-dipole terminus (its middle atom N, O or S), a dipolarophile atom | as above, the dipole's other terminus two bonds away |
| `cycloaddition-2-2` | an alkene or alkyne atom on each partner | as above, each atom's multiply bonded neighbour |

Within a role, prefer the higher-ranked candidate: the ranks follow the Fukui index that fits the role. A weak nucleophile (a neutral alcohol or ether O) needs deprotonation or activation, which this workflow never does: prefer a strong one, and if the step needs the deprotonated form, run `sites` on that protomer. When the chemistry disagrees with the ranks, as it can where a heteroatom dominates the indices, follow the chemistry and say why. For a partner that is an existing job, `orcamon sites` lists its candidates the same way.

Show the pair with `orcamon focus partners/PARTNER_A --beside partners/PARTNER_B --atoms ATOM_I --beside-atoms ATOM_J`. It turns the two picked atoms to face each other, each numbered in its own molecule.

Then run `orcamon propose partners/PARTNER_A partners/PARTNER_B --class CLASS --atoms aI bJ`, which writes `set.json` in the reaction folder and prints the whole set. A class may have more than one candidate for one companion (two non-equivalent H's on a nucleophile, two leaving groups); `propose` then refuses naming them, and a third atom in `--atoms` names the one you mean. A pair the class does not fit is refused with the reason: choose another class or another pair. Only orcamon writes a set; never write one by hand.

When the person gave a product, run the `--product` route instead: `orcamon propose partners/PARTNER_A partners/PARTNER_B --product 'PRODUCT_SMILES'` searches the atom mappings from the partners onto the product and writes the smallest Bond-change set that explains it, up to five changes. A product of another formula, or one that needs more than five changes, is refused with the reason; a product whose smallest set forms no bond between the partners is refused too, because it is not a reaction of two partners. When the product has several non-equivalent smallest sets, `propose` writes nothing and prints them as numbered options: show them as the question's choices and, once the person picks one, run the same command again with `--option N`. Only orcamon writes a set; never write one by hand.

In the same turn, ask one question showing the set exactly as `propose` printed it, each bond as `forms A3(C)–B5(O) (Reacting pair) · forms …`, with its source, and the class and your reason for the pair in one line. The options are:

- the set is right (recommended);
- different atoms or another class: the person says which, or clicks them at `s` as `a3 b5`;
- when `propose` printed numbered options, each option is a choice, recommended first;
- a molecule is wrong: the person says which.

For a wrong molecule, ask what it should be, write its new SMILES into a new folder, and run turn 1 again for it.

When `orcamon focus` exits 2 there is no TUI. Give each partner's SMILES, the class and the set with its atoms, elements and bonded neighbours, and ask the same question in words.

## The question between the steps

Ask once, right after step 1's confirmation and before any job is started.
State:

- the level: **GFN2-xTB**, with ALPB. The level is not asked. A person who
  wants another xtb-family level (GFN1-xTB, GFN-FF) says so, and you use it in
  every `--keywords` line. A DFT level is not this skill's: say so and name
  the refinement routes the report ends with.
- the solvent: propose the project's own from `orcamon ls --levels` when it
  has one, else ask with "none" among the options. With none, every line
  below drops its solvent: no `--solvent SOLVENT` on the CREST and docking
  lines, and `! XTB … PALn` with no `ALPB(SOLVENT)`.
- the total charge: the sum of the two partners' charges from `new --smiles`.
- the multiplicity: a singlet when both partners are singlets, as DOCKER will
  report. State an open-shell partner's case as DOCKER reports it.
- the jobs the run may write, as a per-EC template rather than every path: the
  two conformer searches (naming any rigid partner skipped), the docking job,
  then for each EC G (up to 3) the optimisation, the resolved set, the Aligned
  EC's constrained and free jobs, the six push steps and the Target complex's
  free job, the NEB-TS `Freq`, the IRC and the RC and PC `Opt Freq` jobs, and
  the push's `OptTS Freq` when the NEB-TS fails, its TS fails the gate or its
  IRC is another reaction. Give
  a time estimate, and warn when a large flexible partner makes CREST take
  hours.

The options, recommended first, are: **go**; **change the solvent**; **stop**.
The charge and multiplicity are not changed here: a wrong value means a wrong
partner, which goes back to step 1 with a new SMILES.

A yes covers every job in the template, the fallbacks and the run rules below
included. Ask again only when the run changes direction: going back to step 1
after the no-barrier branch.

## Cores and the TUI

Every ORCA job written with `--keywords` carries `PALn` on that line. n is
the machine's physical core count (`lscpu`: cores per socket times sockets;
ORCA's MPI counts cores, not hardware threads) divided by the number of
chains running at the same time, rounded down to a value ORCA has a keyword
for: 2 to 8, 16, 32 or 64. Below 2, leave `PALn` out. On 24 cores with three chains,
n is 8. The docking job runs serially: `dock` writes no `%pal`, and the
estimate counts it as serial (measured: about ten minutes for three guest
conformers on a 27-atom complex). Serial is the measured choice: with
`PAL4` or `PAL8` the same docking job keeps the same poses but takes 1.4 to
2.1 times as long. CREST takes every CPU, and the
two searches run one after the other.

Every writer (a derive, dock or displace command) and every run command in the
chains takes `--no-focus`. Focus the person's TUI only at a gate (a push
profile, a TS mode) and in the report.

## Conformers

A partner is rigid when `orcamon sites` reports `rigid: yes`; its step-1 job
is its only conformer. A flexible partner gets a CREST search, and `crest/` is
made first, for a flexible partner only: `mkdir -p crest`.

For each flexible partner, write `orcamon derive partners/PARTNER --crest imtd-gc --md-method gfnff --method gfn2 --quick-mode quick --solvent SOLVENT --no-focus --draft crest/PARTNER`, start it with `orcamon run crest/PARTNER --no-focus`, and follow it with `orcamon wait crest/PARTNER --until done --timeout SECONDS`, run in the background with SECONDS longer than the search needs, as `crest.md` says (or `orcamon wait crest/PARTNER --report`, ending the turn, where the shell cannot background a command). The two searches run one after the other, each with every CPU. `orcamon energies` then gives the conformers; conformer 1 is the lowest. GFN-FF samples the dynamics and GFN2-xTB ranks the ensemble, both under ALPB in SOLVENT.

## Host and guest, and docking

The guest is the partner with more conformers, a rigid partner counting one;
on a tie, the one with more atoms. Say which is which in your next message; it
is not a question.

- **A flexible guest.** Dock its lowest three conformers, or all of them when
  it has fewer: `orcamon dock HOST GUEST --host-atom HOST_ATOM --guest-atom GUEST_ATOM --guest-points 1,2,3 --solvent SOLVENT --no-focus --draft ec`.
- **A rigid guest, or a guest with one conformer.** It takes no
  `--guest-points`: `--point` is refused on a step-1 job, and its latest
  geometry is the default: `orcamon dock HOST GUEST --host-atom HOST_ATOM --guest-atom GUEST_ATOM --solvent SOLVENT --no-focus --draft ec`.

HOST and GUEST are the CREST jobs, or a rigid partner's step-1 job
`partners/PARTNER`. `dock` accepts a `new` draft that never ran. HOST_ATOM and
GUEST_ATOM are the reacting pair's atoms on the host and on the guest, each in
its own partner's numbering: ATOM_I goes with PARTNER_A, whichever of the two
is the host. `dock` prints the EC atom numbers of the pair, EC_I and EC_J,
which every later job uses. Start the docking job with
`orcamon run ec --no-focus` and follow it with `orcamon wait ec --until done --timeout SECONDS`, SECONDS covering the serial docking.

A docking job that fails with the `docker_topology` flag kept no pose:
DOCKER's topology check discards a pose whose bonds changed while it was
optimised, and a pair that reacts as it docks changes them in every one. Move
it aside, `mv ec ec-topology`, write the docking line again with
`--no-topology-check`, `--no-focus` as before, and run and wait for it. The poses then hold whatever
formed, and step 2 says what that is. A second failure ends the run as a
failed job. This retry is covered by the consent.

- With two or more guest points, **EC G** is the docking job's point G, guest
  conformer G's best complex. A guest DOCKER kept no pose for is not among the
  points `orcamon energies ec` lists, and is no EC: follow the points it lists,
  and divide the cores between those chains. `derive ec --point G` refuses a
  point that is not there.
- With one guest point, read the job pose by pose: there is one EC, and **EC
  1** is the structure `orcamon energies` names as `job.docker.xyz` (not
  necessarily point 1).

After docking, make each EC's folders: `mkdir -p ec-G/push` for each G. A
writer makes its draft folder only inside one that exists.

## The chain, per EC

Each chain lives in `ec-G/` and runs its jobs in order; the chains run at the
same time and are waited on together, for example `orcamon wait ec-1/ts ec-2/ts ec-3/ts --all --until done`. Every `--keywords` line is `! XTB ALPB(SOLVENT) … PALn`, where `…` is the run type. Start each job with `orcamon run JOB --no-focus` and follow it with `orcamon wait JOB --until done --timeout SECONDS`.

1. **Optimised EC.** Write `orcamon derive ec --point P --keywords '! XTB ALPB(SOLVENT) Opt PALn' --no-focus --draft ec-G/opt`, where P is EC G's point: G with two or more guest points, and with one guest point the structure `orcamon energies` names as `job.docker.xyz`. It drops `%DOCKER` and writes DOCKER's final charge, and it removes the docking bias that ORCA would keep on in its final optimisation. Then add a multi-line `%geom` block to the draft, before starting it:

   `%geom`
   `MaxIter 400`
   `end`

   Every later draft of the chain keeps it -- the Aligned EC, the push steps, the Target complex, the NEB-TS, the IRC and the endpoints, and the fallback TS -- so it is written once. ORCA's default of 50 cycles often stops an endpoint optimisation of a docked complex before its frequencies, and a push step before it relaxes.
2. **The resolved set.** `orcamon propose --resolve ec-G/opt --out ec-G/set.json` writes the set in this EC's own numbering. It picks the symmetry-equivalent atoms that put the set's forming pairs closest. If it refuses because the EC already holds the set's product, the EC reached the product without a barrier: say **barrierless, product reached**, and stop the chain before any Aligned EC. If it refuses because the complex has reacted into another product, the pair reacted on its own into something the set does not plan: report **another reaction** with the bonds the refusal says it formed and broke, and stop the chain the same way. Any other refusal is **built failed** with its reason, and the chain stops the same way.
3. **The Aligned EC.** `orcamon derive ec-G/opt --from-set ec-G/set.json --stage aligned --push 1/6 --push-start ec-G/opt --keywords '! XTB ALPB(SOLVENT) Opt PALn' --no-focus --draft ec-G/align/s1`, start it and wait; then s2 from `ec-G/align/s1`, and so on to s5, each with its own K and `--push-start ec-G/opt`; the sixth, from `ec-G/align/s5` with `--push 6/6`, is drafted as `ec-G/aligned-constrained`. Then `orcamon derive ec-G/aligned-constrained --like ec-G/opt --no-focus --draft ec-G/aligned`, start it and wait. The steps bring every bond the set forms between the partners from its length in the optimised EC to its covalent sum + 1.2 A; the free job relaxes the last into the **Aligned EC**. Then `orcamon changes ec-G/opt ec-G/aligned --against ec-G/set.json`: a match is **barrierless, product reached**, and the chain ends with no Target complex and no TS.
4. **Drift.** Measure every formed bond between the partners in `ec-G/aligned` with `orcamon measure ec-G/aligned I J`. When one ends past its covalent sum + 2.0 A, the path's start **S** is `ec-G/aligned-constrained`; otherwise S is `ec-G/aligned`. It is not asked.
5. **The push and the Target complex.** Write `orcamon derive S --from-set ec-G/set.json --stage target --push 1/6 --push-start S --keywords '! XTB ALPB(SOLVENT) Opt PALn' --no-focus --draft ec-G/push/s1`, start it and wait; then s2 from `ec-G/push/s1`, and so on to s6, each with its own K and `--push-start S`. Each holds every set bond K/6 of the way from its length in S to its target; a broken bond that is already past its target in S is held at its length there. After each step, `orcamon changes S ec-G/push/sK` lists the bonds it formed and broke: one that is not in the set means the step pulled the partners into another bond. Move that step aside (`ec-G/push/sK-unheld-1`) and write it again from the step before with `--push-hold I J` for each such pair, which holds the pair at its length in the step it starts from, the last one before the bond changed; every later step keeps the same `--push-hold` pairs. Redo a step at most twice, and only for a pair not yet held. When ORCA refuses a held redo (`GSTEP: could not impose initial constraints`), move it aside as `ec-G/push/sK-refused`, move the unheld step back, and go on from it without holding more. Then `orcamon derive ec-G/push/s6 --like ec-G/opt --no-focus --draft ec-G/target`, start it and wait: the free optimisation relaxes the last step into the **Target complex**. Then `orcamon changes S ec-G/target --against ec-G/set.json`. A mismatch is a Target complex that reverted; `orcamon changes S ec-G/target` then says where to. With no bond formed or broken it reverted to S: NEB-TS has no product end, so the chain goes to the push fallback (step 11), for a set of any size. With any bond listed it reverted to another minimum, which is NEB-TS's product end: the chain goes on to step 7, and the IRC says what its TS connects.
6. **See the two ends.** `orcamon focus S --beside ec-G/target` shows the Aligned EC and the Target complex together, so the person sees the two ends the path joins before it starts. This line is in this file only; it is not started by a headless run.
7. **NEB-TS.** `orcamon derive S --like ec-G/opt --neb-ts ec-G/target --neb-images 8 --keywords '! XTB ALPB(SOLVENT) NEB-TS Freq PALn' --no-focus --draft ec-G/ts`, start it and wait. `--like ec-G/opt` takes the optimised EC's constraint-free input: when S is `ec-G/aligned-constrained`, its `Constraints` group would come along, and ORCA refuses internal-coordinate constraints in an NEB. It needs no TS guess: ORCA runs the path between the two ends and returns the saddle. `orcamon energies ec-G/ts` gives the path: a NEB path whose highest image is its first or its last, with a Target complex that matched, is **barrierless, product reached**, and the chain ends before the gate; with a Target complex that reverted to another minimum, the chain goes to the push fallback (step 11).
8. **The gate.** Exactly one imaginary mode of 50 cm⁻¹ or more (a softer one beside it is a loose complex's soft mode, as at the endpoints), with both atoms of at least one change in the set among the 8 atoms `orcamon freqs --mode` lists by default -- the resolved set's EC numbers, not the Reacting pair alone -- or a mode whose largest-moving atom is a hydrogen a change of the set moves. A hydrogen transfer's mode is the hydrogen's own: the heavy atoms it moves between barely move, and the listing can leave them out. Show the mode with `orcamon focus --mode`. The `freq_missing` flag is trusted as the TS procedure already does.
9. **Duplicates.** A TS that passes the gate is compared with every passing TS of a lower-numbered EC. It is a duplicate when its energy is within 0.4 kJ/mol, its imaginary frequency within 5 cm⁻¹, and **every** bond in the set is within 0.02 Å. `orcamon compare` is not used: it does not align, so it gave 0.43 Å RMSD between the same saddle found by `OptTS` and by NEB-TS, and it would miss equivalent atoms and mirror images. A duplicate's chain stops there, and the report names it as a duplicate of the earlier one. orcamon writes nothing into a finished job, so the duplicate is recorded only in the report.
10. **IRC and endpoints.**
    - **IRC.** `orcamon derive ec-G/ts --irc --irc-steps 50 --keywords '! XTB ALPB(SOLVENT) IRC PALn' --no-focus --draft ec-G/ts/irc`, with 50 steps.
    - **Which end is which.** Take the end points `orcamon energies` lists and, at each, measure every bond the set forms. The RC is the end at which **fewer** of those bonds are bonded (`connectivity`'s rule); on a tie, it is the end where the sum of their distances is **larger**. `orcamon measure ec-G/ts/irc I J --point N` gives each distance. It is not asked.
    - **Endpoints.** Each end gets an `Opt Freq` with `--inhess ec-G/ts`, into `ec-G/ts/RC` and `ec-G/ts/PC`: `orcamon derive ec-G/ts/irc --point N --keywords '! XTB ALPB(SOLVENT) Opt Freq PALn' --inhess ec-G/ts --no-focus --draft ec-G/ts/RC` (and the same with `--draft ec-G/ts/PC`).
    - **Endpoint gate.** No imaginary mode of 50 cm⁻¹ or more. An endpoint left with an imaginary mode is displaced along it once, `orcamon displace ec-G/ts/RC --mode N --inhess ec-G/ts/RC --no-focus --draft ec-G/ts/RC-2`, and re-optimised with `orcamon run ec-G/ts/RC-2 --no-focus`, under the consent. `--inhess` seeds the retry with the endpoint's own Hessian from its frequencies; the TS's, which the endpoint started from, would carry the saddle's curvature into it. A mode under 50 cm⁻¹ left after that is a loose complex's soft mode, the flat surface between two weakly bound molecules: the endpoint counts as a minimum, and the report names the mode and its frequency. A mode of 50 cm⁻¹ or more after the retry is reported, not retried. An endpoint that stopped at its iteration limit has no frequencies (`opt_not_converged`, `freq_missing`): the TS's Hessian it started from can stall it on a flat product. Re-optimise it once from its last geometry with its own Hessian, `orcamon derive ec-G/ts/PC --like ec-G/opt --keywords '! XTB ALPB(SOLVENT) Opt Freq PALn' --no-focus --draft ec-G/ts/PC-2`, and gate the retry the same way.
    - **The set's check.** `orcamon changes ec-G/ts/RC ec-G/ts/PC --against ec-G/set.json`: a match is the planned reaction; a mismatch is **another reaction**, reported with the bonds it saw instead. Its saddle lies off the path from S to the Target complex, where NEB-TS's TS search can slide to the saddle of a later step whose IRC starts at another minimum, not at the EC, so the chain goes on to the push fallback (step 11) when the push has an interior maximum, and the report gives both TSs.
11. **The push fallback.** It runs when the Target complex reverted to S, or when the NEB-TS job fails, its TS fails the gate, its IRC is another reaction, or its path to a minimum the Target complex reverted to has no barrier, for a set of any size. The guess is the push step with the highest final energy among s1..s(N-1), from `orcamon energies`; a tie goes to the lowest K.
    - **No interior maximum.** When the highest of S, s1..sN is S or sN, the chain writes no TS and stops: **no barrier** after a matched Target complex, **no stable product** after a reverted one.
    - **The TS.** `orcamon derive ec-G/push/sK --like ec-G/opt --keywords '! XTB ALPB(SOLVENT) OptTS Freq PALn' --no-focus --draft ec-G/push/ts`, with K the guess. A push step's input holds the push's `Constraints` group, so `--like ec-G/opt` takes the optimised EC's constraint-free input; without it the OptTS would hold every set bond fixed. Add two lines to the draft's `%geom` block, the one step 1 started: `Calc_Hess true` and `TS_Active_Atoms {A B C …} end`, naming every atom of `resolved.changes` once, ascending. Start it and wait.
    - **The same gate, duplicates, IRC and endpoints**, all under `ec-G/push/ts`: `orcamon derive ec-G/push/ts --irc --irc-steps 50 --keywords '! XTB ALPB(SOLVENT) IRC PALn' --no-focus --draft ec-G/push/ts/irc`, then the RC and PC, then `orcamon changes ec-G/push/ts/RC ec-G/push/ts/PC --against ec-G/set.json`. A `push/ts` that fails or fails the gate is **gate failed: no TS passed**.
12. **Barrier.** `orcamon barrier TS RC PC --ts-freq TS --rc-freq RC --pc-freq PC`, with the same GFN2-xTB jobs as both inputs. `barrier` takes any finished job with a final energy. Label the result "exploratory GFN2-xTB" wherever it appears. The report states that ΔG‡ has no standard-state term: the RC, TS and PC are one species each, so it cancels.

## Run rules

These are covered by the consent:

- A push step that ends at its iteration limit is used like the others. Its
  energy still enters the profile; the fallback TS's gate is the check.
- A Target complex that reverted to S, or a NEB-TS job that fails, whose TS
  fails the gate or whose IRC is another reaction, sends every set size to the
  push fallback. A Target complex that reverted to another minimum goes to
  NEB-TS first.
- An IRC that ends at its step limit (`irc_not_converged`) still gives its last
  points to the endpoint optimisations.
- A job that fails outright ends its chain, and the report says where.

## No stable product, and barrierless

Three ends are not a failed search:

- **Barrierless, product reached.** The optimised EC already holds the set's
  product (step 2), the Aligned EC's free optimisation already matches the set
  (step 3), or the NEB path's highest image is its first or last with a
  matched Target complex (step 7). Say so, and do not run a gate, an IRC or the
  push fallback for it.
- **No stable product.** A Target complex that reverted did not reach a
  product at this level, for a set of any size, and its push profile has no
  interior maximum for the fallback to start from. When the Target complex is an
  ion pair, add "try solvent", and offer the next-ranked class or pair as a new
  consent.
- **No barrier.** A push whose fallback found no interior maximum -- its
  highest energy is S or sN -- stops before its TS. The push profile in the
  report shows why.

Going back to step 1 with `sites`'s next-ranked pair is a new consent.

## Report

For each distinct TS, give:

- the EC it came from and the Bond-change set it was planned from;
- its imaginary frequency;
- the Reacting pair's distance at the TS;
- the exploratory GFN2-xTB ΔE‡ and ΔG‡, forward and reverse;
- its RC and PC, and whether the RC is the optimised EC;
- whether `orcamon changes TS/RC TS/PC --against ec-G/set.json` matched the
  planned set, and when it did not, the bonds it saw instead;
- the job paths;
- the duplicates merged into it.

Also give the push profile: the final energy of S and of each `ec-G/push/sK`,
from `orcamon energies`, and the push peak: the highest of s1..sN minus S, in
kcal/mol, labelled "push peak, constrained (GFN2-xTB)". It sits beside the
NEB-TS barrier and is never presented as the barrier: it is a constrained
profile's upper estimate, not a saddle.

Also give the chains that are barrierless, have no stable product or no
barrier, or failed, and any fallback or run rule used. Show the lowest TS's
mode with `orcamon focus --mode`. State that ΔG‡ has no standard-state
term, since its endpoints are complexes.

The TS, its optimised EC and its RC and PC are the **Seed set** for that TS:
starting geometries for a refinement, not a result. The report ends by naming
the refinement routes and starts none of them:

- `ts-multilevel.md`;
- a DFT `OptTS Freq` derived from the seed TS;
- `barrier.md`'s single points on the existing `irc/`, `RC/` and `PC/`.

## Where it lands

```
<root>/PARTNER_A-PARTNER_B/
  partners/PARTNER_A/  partners/PARTNER_B/     step 1 (#239)
  crest/PARTNER_A/     crest/PARTNER_B/        not written for a rigid partner
  ec/                                          the docking job
  ec-G/opt/                                    optimised EC G
  ec-G/set.json                                the set resolved to this EC
  ec-G/align/s1/ … ec-G/align/s5/              the approach's first five steps
  ec-G/aligned-constrained/  ec-G/aligned/     its sixth, and the Aligned EC
  ec-G/push/s1/ … ec-G/push/sN/                the push's six steps
  ec-G/push/ts/  ec-G/push/ts/irc/  ec-G/push/ts/RC/  ec-G/push/ts/PC/
                                               the fallback, when the Target
                                               complex reverts to S or NEB-TS
                                               finds no planned TS
  ec-G/target/                                 the free optimisation of sN
  ec-G/ts/                                     NEB-TS Freq
  ec-G/ts/irc/  ec-G/ts/RC/  ec-G/ts/PC/       under the TS that passed
```

A constrained job and its free job are siblings rather than nested, because
`derive` never writes a draft into a directory that already exists. Each
draft carries its Note and Provenance line, as every writer does.
