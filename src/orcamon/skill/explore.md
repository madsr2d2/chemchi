# Exploring two partners

## Contents

- The workflow
- Present the partners
- Propose the Search region
- Enumerate
- The three consent points
- The screen
- The push, then the TS search
- Reading the table
- Cores, and what is written
- When the person already knows the reaction

## The workflow

Given two partners and no product, explore every reaction the pair could
undergo within bounds the person sets. orcamon enumerates the pair's
**Candidates** (its Bond-change sets), screens each one's product cheaply,
pushes the survivors toward their Target complexes, and searches the top
ones for a transition state (TS). The result is one table of the reactions
the IRCs observed, each with every distinct TS that reached it and its
**Seed set**.

Every question here is the person's. The agent proposes the structures, the
bounds, the Search region and the answers; the person confirms or changes
them. Ask each through the ask-user widget, with options and your
recommendation. Do not start a tier the person has not approved.

The reaction coordinate is the **Bond-change set**: every bond the step forms
or breaks, between the partners or within either. The **Reacting pair** is
the set's first bond formed between the partners; docking brings those two
atoms together. Only orcamon writes a set: never write one by hand, and
never write a Candidate.

The workflow has three tiers, one command each, run from inside the Reaction
folder:

- `--screen` optimises each Candidate's product at GFN2, in the run's
  solvent, and records whether it held its bond graph and its reaction energy;
- `--push` docks one encounter complex per distinct Reacting pair and pushes
  every Candidate under the Energy ceiling toward its Target complex;
- `--ts` runs NEB-TS, its gate, the IRC and the fallback for the top
  Candidates by push peak, and writes `explore.md`.

`--status` prints where the folder stands and starts no job. Under the
totals it gives one line per Candidate: its rank, stage, whether it reached
its product, its push peak on each EC, and the TS it found. `--json` carries
the same rows under `candidates`, with its own `schema`.

## Present the partners

This step confirms the molecules. It takes two turns, a show and a proposal,
with nothing run between them: no `ls`, no `connectivity`, no reading back
what you wrote. The structures only need to be recognisable; the conformer
search comes later.

**Turn 1: show.** Write each partner's SMILES yourself, one molecule each,
with no atom-map numbers. The SMILES is where your choices live: the
protonation state at the project's conditions, the tautomer, and the
stereochemistry the person named or the common form. Use a job in the root
instead only when the person points at one. Then run one command line:
`mkdir -p PARTNER_A-PARTNER_B/partners && cd PARTNER_A-PARTNER_B && orcamon new --smiles 'SMILES_A' --no-focus --draft partners/PARTNER_A && orcamon new --smiles 'SMILES_B' --no-focus --draft partners/PARTNER_B && orcamon sites partners/PARTNER_A && orcamon sites partners/PARTNER_B; orcamon focus partners/PARTNER_A --beside partners/PARTNER_B`.
`orcamon focus` comes last, after a `;`, so the sites are listed even when
there is no TUI. Run every later command from inside
`PARTNER_A-PARTNER_B`.

`orcamon new` embeds the SMILES with RDKit, cleans it with MMFF, and takes the
charge and multiplicity from it. It refuses an unassigned stereocentre;
assign one and say which. When it reports another tautomer, remember that
RDKit's canonical tautomer is a convention, not a stability prediction. Keep
yours unless the chemistry says otherwise, and say why in your next message.
Do the same when the multiplicity is not the one you meant. Never write
coordinates yourself. A partner a SMILES describes badly, such as a metal
complex or a macrocycle whose ring shape matters, comes from a structure file
the person gives, with `orcamon new FILE --charge C --mult M --draft partners/PARTNER`.

These two drafts are the only files written before the first consent, and
they are never run; the enumeration starts from them. `orcamon sites`'s xtb
calculation is analysis, not a job.

**Turn 2: propose the Search region.** A weak nucleophile (a neutral alcohol
or ether O) needs deprotonation or activation this workflow never does:
prefer a strong one, and if the step needs the deprotonated form, run `sites`
on that protomer. A large molecule's search stays small when only the atoms
that may react are marked: a **Search region** is a list of partner atoms,
each as a partner letter and a 0-based number (`a3 b5`). A marked heavy atom
brings its own hydrogens. Propose the region from the `sites` lists, pairing
a donor role on one partner with an acceptor role on the other where the
person named a target, and say which atoms and why. The person confirms it or
changes the atoms.

Show the region with `orcamon focus partners/PARTNER_A --beside partners/PARTNER_B --atoms ATOM_I --beside-atoms ATOM_J`
for two picked atoms. It turns the two picked atoms to face each other, each
numbered in its own molecule.

## Enumerate

Run `orcamon propose partners/PARTNER_A partners/PARTNER_B --enumerate --atoms ...`,
which writes `candidates.json` in the reaction folder and prints two counts:
the Candidates the bounds give without the Search region, and the count with
it. The difference is what the region rules out. The bounds are
`--max-form` (default 2), `--max-break` (default 2) and `--max-changes`
(default 5); ask the person for all three, with the defaults recommended, and
show both counts before anything computes. Each Candidate is a distinct
Bond-change set up to symmetry, ranked fewest changes first.

A Candidate is a valid molecule only when RDKit's bond-order assignment and
sanitisation accept its product, so the count is already the chemically
possible one. `--pick N --candidates candidates.json --out cN/set.json`
writes Candidate N as a set file when the person asks to see one.

## The three consent points

The person's three approvals are, in order:

1. **The bounds, the Search region and the solvent**, before the enumeration
   and the screen. Ask for the bounds and the region, then for the solvent:
   an ALPB solvent, or gas phase. There is no default solvent; every energy
   that follows is in the medium the person names. `--screen` records it.
   The screen's estimated time is 0.21 core-seconds per distinct product
   species, from the measured set; say how many species the Candidates hold
   and how long that is on the machine's cores.
2. **The Energy ceiling**, after the screen. The screen prints how many
   Candidates +30, +60 and +90 kcal/mol keep. Recommend +60, show the counts
   beside the choice, and run `--push --ceiling KCAL` with the person's
   answer. The push's estimated time is one minute per Candidate.
3. **K**, the top Candidates per docking to search, after the push. The push
   prints how many Candidates reached their product and the TS tier's count
   and time at the default K = 10 per docking. Recommend it and run
   `--ts --top K` with the person's answer; the TS tier's estimate is 3.5
   minutes per Candidate.

A Candidate above the ceiling stays in `candidates.json`, marked
`above_ceiling`, and is never pushed or deleted: releasing it later needs no
rerun. A Candidate whose product has unpaired electrons is kept and marked
but not run unless the person allowed open-shell products at the screen.

## The screen

`orcamon explore FOLDER --screen --solvent NAME` (or `--solvent none`)
optimises every distinct product molecule with GFN2 in the run's solvent and
records, for each Candidate, whether the product held its bond graph
(`stable`), its reaction energy in kcal/mol (products minus partners, at the
same level and solvent), whether it is above the ceiling, and whether it is
open-shell. A product that rearranges under optimisation is unstable: the
chain never spends time on a product the level cannot hold. The screen runs
in a temporary folder and writes no job. It prints the ceiling counts and the
push tier's count and estimated time.

## The push, then the TS search

`orcamon explore FOLDER --push [--ceiling KCAL]` docks one encounter complex
per distinct Reacting pair, under `dock-<A>-<B>/`, and runs each Candidate's
chain on those encounter complexes under `c<rank>/ec-G/`: the optimised
encounter complex, the set resolved onto it, the Aligned EC with its drift
rule, the push steps and the Target complex. It records whether each
Candidate's push reached its product, and its **push peak**: on each EC the
highest push step minus the start, in kcal/mol, and for the Candidate the
lowest of those, its best EC's. The small optimisations are single-core jobs
run several at once.

`orcamon explore FOLDER --ts [--top K]` takes the top K Candidates by push
peak, per docking, and runs NEB-TS, the gate, the duplicate rule, the IRC with
its RC and PC, `changes --against`, and the push-peak OptTS fallback. The
NEB-TS, OptTS and IRC jobs use all the cores, one at a time. No Candidate is
skipped because another's IRC reached its reaction: a lower saddle for that
reaction can still be found, and identical saddles are merged. Each TS's
`orcamon changes --against` check says whether its IRC is the planned
reaction; one that is another reaction is reported as such.

Each tier skips finished work, so a cut exploration resumes where it
stopped. A failed job ends only its own EC's chain: a failed NEB-TS goes to
the push fallback, the Candidate's other ECs still run, and a chain that ends
on a failed job is named `job failed` with the job and its reason. A failed
job is retried on the next call, except a NEB-TS whose output shows an ORCA
error: it is not rerun and the call goes straight to its push fallback, so
move its folder aside to retry it. A NEB-TS that stopped without an ORCA
error, as when a reboot or `orcamon stop` killed it, is started again on the
next call. A job moved aside (`ts.crashed`) is not part of the chain, so
moving a NEB-TS folder aside retries it. A `run` the program refuses for its
input, or a `derive` it refuses for its draft, ends only that EC, with a
printed note and no failure recorded; fix the cause and the next call tries
the job again. A `wait` that times out, or a Ctrl-C, still stops the whole
command.

## Reading the table

`explore.md` in the Reaction folder has one row per observed reaction, keyed
by the observed condensed graph's isomorphism class: its changes (for
example `forms C–O · breaks O–H`), its reaction energy, and its best barrier.
Its header counts the Candidates that entered the TS search, the distinct TSs
that passed the gate, and the distinct reactions the IRCs observed; the same
three numbers are what `--ts` prints.
Under each reaction, every distinct TS is listed by barrier, with its
imaginary frequency, the Candidate that found it, and its **Seed set**: the
TS, its optimised EC, and its RC and PC jobs. Every Candidate under the
Energy ceiling that found no passing TS is listed with its **miss stage**
(`barrierless, product reached`, `no stable product`, `no barrier`,
`gate failed`, `endpoints failed`, `another reaction`, `job failed` or
`built failed`); one the `--top` left unsearched is listed apart, as **not
searched**, with its push peak, so a larger `--top` releases it. A Candidate
whose furthest job is still running, or was killed, reads `not finished:
<job> (<status>)`: it is not a miss stage and the scorer never sees it. A
Candidate with another EC that reached a stage keeps that EC's stage, though
not for `job failed`: a job still to run outranks another EC's crash. A
selected Candidate whose search did not start reads **not searched** with the
reason (a refusal, or the stop that came before it), and no advice to raise
`--top`.

Barriers are exploratory GFN2-xTB, E(TS) − E(RC), and the push peak is never
presented as the barrier. Every barrier and Seed set is a starting point for
a refinement, not a result: name `ts-multilevel.md`, a DFT `OptTS Freq`
derived from the seed TS, and `barrier.md`'s single points on the existing
`irc/`, `RC/` and `PC/` as the routes, and start none unless the person asks.

## Cores, and what is written

The tiers divide the machine's physical cores the same way the chain does:
the screen and the push's small jobs run one core each, several at once; the
NEB-TS, OptTS and IRC jobs take all the cores, one at a time. `--cores N`
caps the count.

Every job is an ordinary folder the TUI shows, grouped per Candidate, so the
person can read the work and fold each Candidate into one line. The Reaction
folder holds `candidates.json`, `dock-<A>-<B>/`, `c<rank>/ec-G/…` and
`explore.md`; nothing else is the command's to write.

## When the person already knows the reaction

A given product keeps only the Candidates that make it: run
`orcamon propose partners/PARTNER_A partners/PARTNER_B --enumerate --product 'PRODUCT_SMILES'`.
The bounds rise to the smallest set that reaches the product, up to
`--max-changes`; a product beyond that is refused with its count, and the
Candidates are ranked fewest changes first. The three consent points are the
same, and the screen runs on those Candidates only.

A given mapped reaction is the one Candidate:
`orcamon propose partners/PARTNER_A partners/PARTNER_B --enumerate --mapped REACTION`,
with both sides' atoms mapped. The exploration then has one consent point,
and the screen runs on that one Candidate.
