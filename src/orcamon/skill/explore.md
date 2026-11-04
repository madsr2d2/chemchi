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
or breaks, between the partners or within either. One unbiased docking gives
the **Start pool**: every pose DOCKER optimised, numbered by ascending
energy. A Candidate shortlists the closest distinct poses, pushes them all,
and searches the TS from the one whose push is cheapest. Only orcamon writes
a set: never write one by hand, and never write a Candidate.

The workflow has three tiers, one command each, run from inside the Reaction
folder:

- `--screen` optimises each Candidate's product at GFN2, in the run's
  solvent, and records whether it held its bond graph and its reaction energy;
- `--push` docks one Start pool under `dock/`, then pushes every Candidate
  under the Energy ceiling from its shortlisted poses toward its Target
  complex;
- `--ts` runs NEB-TS, its gate, the IRC and the fallback for every Candidate
  under the ceiling, lowest push top first, from its push-chosen starts.

Every tier rewrites `explore.md` from what the folder holds: the partners, the
level and solvent, the bounds and ceiling, where the folder stands, the
funnel, the reference, the products and the Candidates that found no TS, and
the Seed sets to refine. A later tier rewrites it, so a `--screen` or `--push`
run again in a folder holding TSs still lists them.

`--status` prints where the folder stands and starts no job. Under the
totals it gives one line per Candidate: its rank, stage, whether it reached
its product, its push peak on each EC (that start's climb from its own Aligned
EC; the choice between starts compares the push's highest energy itself, so
it can differ), and the TS it found, then one line per EC that ended without a
passing TS. `--json` carries the same rows under
`candidates`, with its own `schema`.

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
show both counts before anything computes. Raise `--max-break` to 3 when a
concerted insertion is plausible: O-insertion into a C–H by a dioxirane needs
3. Each Candidate is a distinct Bond-change set up to symmetry, ranked fewest
changes first.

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
   Candidates +125, +250 and +375 kJ/mol keep. The ceiling "keeps products
   with ΔE ≤ +X kJ/mol". Recommend +250, show the counts beside the choice,
   and run `--push --ceiling KJ` with the person's answer. The push's
   estimated time is one minute per Candidate.
3. **The starts**, after the push. The push prints how many Candidates
   reached their product and the TS tier's count and time. The TS search
   takes every Candidate under the ceiling, lowest push top first; each
   Candidate's `--starts N` (default 1) says how many push-chosen starts it
   searches. The consent line reads "N Candidates, about T minutes, go?"; T
   counts each chosen start. At N = 1 one start can run off to another
   reaction, and raising N and running again is the remedy.

A Candidate above the ceiling stays in `candidates.json`, marked
`above_ceiling`, and is never pushed or deleted: releasing it later needs no
rerun. The ceiling judges the value the table shows, so once `reference.json`
exists a pushed Candidate near the line can cross it: the push names it, it
reads `above the ceiling` with no search, and `--ts --ceiling X` releases it.
A Candidate whose product has unpaired electrons is kept and marked
but not run unless the person allowed open-shell products at the screen.

## The screen

`orcamon explore FOLDER --screen --solvent NAME` (or `--solvent none`)
optimises every distinct product molecule with GFN2 in the run's solvent and
records, for each Candidate, whether the product held its bond graph
(`stable`), its product energy in kJ/mol (products minus partners, at the
same level and solvent), whether it is above the ceiling, and whether it is
open-shell. `candidates.json` keeps every stored energy and the ceiling in
kJ/mol, and a reaction energy is taken against the screen's partner sum until
`reference.json` exists. A product that rearranges under optimisation is
unstable: the chain never spends time on a product the level cannot hold.
The screen runs in a temporary folder and writes no job. It prints the
ceiling counts and the push tier's count and estimated time. It writes no
`reference.json`: a flexible partner has no conformer search before docking.

## The push, then the TS search

`orcamon explore FOLDER --push [--ceiling KJ]` docks one unbiased Start pool
under `dock/`, shortlists each Candidate's three closest distinct poses (more
when `--starts` is above three), and runs each Candidate's chain on those
under `c<rank>/ec-G/`: the optimised encounter complex, the set
resolved onto it, the Aligned EC with its drift rule, the push steps and the
Target complex. It records whether each Candidate's push reached its product,
and its **push peak**: on each start the highest push step minus the start, in
kJ/mol, and for the Candidate the lowest of those, its best start's. The small
optimisations are single-core jobs run several at once.

`orcamon explore FOLDER --ts [--starts N]` takes every Candidate under the
ceiling, lowest push top first, and runs NEB-TS, the gate, the duplicate rule,
the IRC with its RC and PC, `changes --against`, and the push-peak OptTS
fallback. N is how many of a Candidate's push-chosen starts get the search,
default 1; a start whose Target complex holds the product beats one whose
does not, and then the lowest push top wins. A `job failed` start hands over
to the next shortlisted start; `another reaction`, `gate failed` and a
barrierless answer end the Candidate there, and raising N and running again
adds the next start to the same folder. The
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

`explore.md` is the one summary of the Reaction folder, rewritten by every
tier. Every energy in it is kJ/mol. It opens with the partners, `GFN2-xTB`,
the run's solvent and `exploratory, not a result`, the bounds and ceiling
(`Bounds: form 2, break 2 · ceiling +250`), `Stands at`, the funnel
`Candidates → stable → under the ceiling → pushed → searched`, the counts
`First steps · TS found · reactions`, and the Reference line. `Stands at: TS
search finished` means every searched Candidate's own jobs have ended;
otherwise it counts the searched Candidates that have not ended (running, killed
or refused), while the funnel's
`searched` count says how many were entered.

The **Reference** is the separated partners, the zero every TS is measured
from, and the lowest docked complex on the same scale, labelled as electronic
energy with no entropy. `reference.json` holds each partner's source and
energy: a flexible partner's lowest conformer, read from its finished CREST
job, and a rigid partner's internal xtb optimisation, run once. A Reference
line that reads `not available: …` says why the reference could not be made
and that the next call will try again; the heights read blank and the
IRC-local barriers still show. `--screen` never makes a reference and
`--status` only reads it; in a folder that holds an optimised EC or a TS but
no `reference.json`, a rewrite reads `not made yet: --push or --ts makes it`.
That line never claims the folder holds nothing when it holds either.

The table is `## Products, cheapest route first`. A **species** is the
multiset of molecules at an IRC end, named by enumeration's bond-order SMILES
or, when none is assigned, by its formula. A **step** is the unordered pair
of its two ends, so a step and its reverse are one step and their TSs are
listed together. Each step is marked:

- **first**, when one end is the reactants;
- **later (step N)**, when one end is an end of step N; connection is read
  through chains, so a later step's own later step is still connected;
- **not connected**, when neither end is the reactants or an end of a
  connected step.

A **product** is every species other than the reactants that ends a connected
step, intermediates included. A product's headline is the lowest, over
connected routes from the reactants, of the route's highest TS height, so a
product reached too late through another step's higher saddle reads that
saddle's height. Products sort by that headline; a product with no connected
route comes last, with no headline. A TS whose two ends are one species is
listed as `no change of bonds` and adds no route; a TS whose IRC end cannot be
read is listed under `## IRC ends not readable` as not connected, and `TS
found` counts both.

Each step line prints its bond changes in the direction its arrow reads. It
shows both ends' complex energies against the separated partners, each
labelled **complex**, and the screen's separated-products energy beside its
product, labelled as the screen's, when a Candidate's graph matches either
way its TS's IRC ran. Its height, its IRC-local barrier and both ends' energies
all come from one TS, its lowest-height one; then each distinct TS is listed by
height, with its own height, its IRC-local barrier, every imaginary mode, the
Candidate that found it, and its **Seed set**: the TS, its optimised EC, and
its RC and PC jobs.

Under `## Candidates with no TS, and why`, every EC that ended without a
passing TS is listed with its **miss stage** and reason (`barrierless, product
reached`, `no stable product`, `no barrier`, `gate failed`, `endpoints
failed`, `another reaction`, `job failed` or `built failed`); a Candidate that
found a TS in one EC and failed in another is listed there too, naming the TS
it found. A Candidate no tier has searched yet is listed apart, as **not
searched**, with its push peak; before any
`--ts` has run, the same line gives the peak with no such advice. A Candidate
whose furthest job is still running, or was killed, reads `not finished: <job>
(<status>)`: it is not a miss stage and the scorer never sees it. A selected
Candidate whose search did not start reads **not searched** with the reason
(a refusal, or the stop that came before it), with no advice to raise a top
that no longer exists.

`## Next steps: refining a Seed set` closes the file with every TS's Seed
set of each connected step, cheapest first, each with its own height. Every height and IRC-local barrier is a
starting point for a refinement, not a result: name `ts-multilevel.md`, a DFT
`OptTS Freq` derived from the seed TS, and `barrier.md`'s single points on the
existing `irc/`, `RC/` and `PC/` as the routes, and start none unless the
person asks. The table holds facts only; put your interpretation in the
conversation, since the next tier rewrites the file.

## Cores, and what is written

The tiers divide the machine's physical cores the same way the chain does:
the screen and the push's small jobs run one core each, several at once; the
NEB-TS, OptTS and IRC jobs take all the cores, one at a time. `--cores N`
caps the count.

Every job is an ordinary folder the TUI shows, grouped per Candidate, so the
person can read the work and fold each Candidate into one line. The Reaction
folder holds `candidates.json`, `dock/`, `c<rank>/ec-G/…`,
`reference.json` once a push or a TS search has made it, and `explore.md`;
nothing else is the command's to write.

## When the person already knows the reaction

A given product keeps only the Candidates that make it: run
`orcamon propose partners/PARTNER_A partners/PARTNER_B --enumerate --product 'PRODUCT_SMILES'`.
Its `starts` defaults to 3, so one bad start does not lose the one Candidate;
`--starts N` overrides it. The bounds rise to the smallest set that reaches the product, up to
`--max-changes`; a product beyond that is refused with its count, and the
Candidates are ranked fewest changes first. The three consent points are the
same, and the screen runs on those Candidates only.

A given mapped reaction is the one Candidate:
`orcamon propose partners/PARTNER_A partners/PARTNER_B --enumerate --mapped REACTION`,
with both sides' atoms mapped. Its `starts` also defaults to 3, and an
explicit `--starts` wins. The exploration then has one consent point, and the
screen runs on that one Candidate.
