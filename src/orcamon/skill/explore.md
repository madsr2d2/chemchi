# Exploring two partners

## Contents

- What this tool is
- The workflow
- Present the partners
- Enumerate
- The consent points
- The screen
- The plan
- The scans and the saddle
- Reading the table
- Cores, and what is written
- Known limits
- When the person already knows the reaction

## What this tool is

Fast, steerable generation of real GFN2 saddles and their reactions for one
pair, as a starting point for higher-level work. It does not claim reliable
barriers or completeness. A run reports the saddles it found and their IRC
ends. A Bond-change set only prompts scans, and a reaction a run did not find
has not been ruled out. Some saddles will not hold up at a higher level, which
is accepted as the price of the speed.

The canonical command prose is `orcamon explore --help` and, for each stock
command named here, its own `--help`.

## The workflow

Given two partners and no product, explore every reaction the pair could
undergo within bounds the person sets. orcamon enumerates the pair's
**Candidates** (its Bond-change sets), screens each one's product cheaply,
docks the guests with xtb, plans the scans, and runs the scans and their
saddles. The result is one table of the reactions the IRCs observed, each with
every distinct saddle that reached it and its **Seed set**.

Every question here is the person's. The agent proposes the structures, the
bounds, the Search region and the answers; the person confirms or changes
them. Ask each through the ask-user widget, with options and your
recommendation. Do not start a tier the person has not approved.

The reaction coordinate is the **Bond-change set**: every bond the step forms
or breaks, between the partners or within either. The workflow has four
tiers, one command each, run from inside the Reaction folder:

- `--screen` optimises each Candidate's product at GFN2, in the run's
  solvent, and records whether it held its bond graph and its reaction energy;
- `--plan` runs CREST, the reference, the ceiling re-mark and the xtb
  docking, then writes `plan.json`: the poses and the planned one-bond and
  concerted scans. It starts no ORCA job;
- `--ts` runs the planned scans, both OptTS stages, the gate, the merge and
  one IRC per distinct saddle. A folder with no `plan.json` gets the planning
  tier's steps first;
- `--status` prints where the folder stands and starts no job.

Every tier that runs work rewrites `explore.md` from what the folder holds;
`--status` reports without rewriting it, so a stale table stays stale until
the next tier. A later tier rewrites it, so a `--screen` or `--plan` run
again in a folder holding saddles still lists them.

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
brings its own hydrogens. Start with the atoms you suspect and widen later if
the result is thin: a wider region means rerunning `propose` and the screen
before `--plan`, and only the new scans run.

Show the region with `orcamon focus partners/PARTNER_A --beside partners/PARTNER_B --atoms ATOM_I --beside-atoms ATOM_J`
for two picked atoms. It turns the two picked atoms to face each other, each
numbered in its own molecule.

## Enumerate

Run `orcamon propose partners/PARTNER_A partners/PARTNER_B --enumerate --atoms ...`,
which writes `candidates.json` in the reaction folder and prints the count
with the Search region. With a region it enumerates only that region, so there
is no whole-space total. The bounds are `--max-form` (default 2),
`--max-break` (default 3) and `--max-changes` (default 5); ask the person for
all three, with the defaults recommended, and show the count before anything
computes. Raise `--max-break` to 3 when a concerted insertion is plausible:
O-insertion into a C–H by a dioxirane needs 3. Each Candidate is a distinct
Bond-change set up to symmetry, ranked fewest changes first.

A Candidate is a valid molecule only when RDKit's bond-order assignment and
sanitisation accept its product, so the count is already the chemically
possible one. `--pick N --candidates candidates.json --out cN/set.json`
writes Candidate N as a set file when the person asks to see one.

## The consent points

The person's three approvals are:

1. **The bounds, the Search region and the solvent**, before the enumeration
   and the screen. Ask for the bounds and the region, then for the solvent:
   an ALPB solvent, or gas phase. There is no default solvent; every energy
   that follows is in the medium the person names. `--screen` records it.
   The screen's estimated time is 0.21 core-seconds per distinct product
   species, from the measured set; say how many species the Candidates hold
   and how long that is on the machine's cores. A species with an open
   stereocentre costs one optimisation per form.
2. **The conformer search**, before `--plan` derives and runs CREST on a
   flexible partner. Name each flexible partner, its atom count, the levels
   the search runs at (GFN2 optimisation on GFN-FF dynamics, quick mode) and
   the solvent; say that a large partner's search takes hours, and claim no
   wall-clock estimate. The plan itself prints the same settings when it
   stops for consent: `--crest-ok A`, `--crest-ok B` or `--crest-ok all` is
   the acceptance, recorded beside the plan, so a resume neither asks again
   nor escalates to a more expensive search. A changed partner, solvent,
   charge, multiplicity, runtype, level, quick flag or constraints file asks
   again; a finished search with the same identity is reused and asks
   nothing. `--refresh-crest A` re-runs a search on purpose, and
   `--crest-floor N` declares the fewest conformers the person will accept.
3. **The plan's counts**, after `--plan`. It prints how many poses, one-bond
   scans and concerted scans the run will make, and how many are new. The
   person approves that count before any ORCA job starts. `--starts N`
   (default 2) sets how many of a Candidate's closest distinct poses it
   scans; `--poses N` sets the docking's `--nfinal` (default 15).

A Candidate above the ceiling stays in `candidates.json`, marked
`above_ceiling`, and is never scanned or deleted: releasing it later needs no
rerun. The ceiling judges the value the table shows, so once `reference.json`
exists a Candidate near the line can cross it: the plan names it, it reads
`above the ceiling` with no scan, and `--ts --ceiling X` releases it. A
Candidate whose product has unpaired electrons is kept and marked but not run
unless the person allowed open-shell products at the screen.

## The screen

`orcamon explore FOLDER --screen --solvent NAME` (or `--solvent none`)
optimises every distinct product molecule with GFN2 in the run's solvent and
records, for each Candidate, whether the product held its bond graph
(`stable`), its product energy in kJ/mol (products minus partners, at the
same level and solvent), whether it is above the ceiling, and whether it is
open-shell. A product whose SMILES leaves a stereocentre open is optimised as
each stereoisomer, and the lowest form that holds its bonds is recorded.
`candidates.json` keeps every stored energy and the ceiling in
kJ/mol, and a reaction energy is taken against the screen's partner sum until
`reference.json` exists. A product that rearranges under optimisation is
unstable: the route never spends time on a product the level cannot hold.
The screen runs in a temporary folder and writes no job. It prints the
ceiling counts, and says to run `--plan` for the docking, poses and scans.

## The plan

`orcamon explore FOLDER --plan [--ceiling KJ] [--starts N] [--poses N]
[--conformers N] [--crest-ok A|B|all] [--crest-floor N]
[--refresh-crest A|B|all]` runs CREST on each flexible partner, makes
`reference.json`, re-marks the ceiling against it, docks both partners'
chosen conformers with `xtb dock --gfn2` in the run's solvent under
`dock/g<N>/` (guest) and `dock/h<N>/` (host), and writes `plan.json`. It
starts no ORCA job. Each flexible partner's chosen conformers
dock against the other partner's lowest: N from each side, with the two-lowest
pair run once. `--conformers N` caps the conformers per partner at 10 by
default and spreads them evenly through the energy-sorted list, first to last.
The docking gives the **Start pool**; each Candidate scans from its
`--starts` closest distinct poses of that pool, and the poses are taken from
different docked conformers while another conformer has one left. The plan
shows the poses and each Candidate's planned scans:

- **one-bond scan**: xtb `$scan` of one changed bond from the pose's distance
  to its target, formed bonds to the covalent sum and broken bonds to 1.6
  times it. A breaking bond to hydrogen is not scanned. A pose and bond is
  scanned once; every Candidate whose own changed bonds include that bond
  shares the scan, and it answers to the first in rank order that planned it.
- **concerted scan**: xtb `$scan mode=concerted` over all of a charge-free
  Candidate's changed bonds at once, once per pose and distinct bond list. A
  Candidate whose changed bond list is that list shares the scan. A charged
  Candidate gets none unless `--charged-concerted` is given, and is listed
  when skipped.

The docking needs xtb 6.7.0 or a build containing PR #1089. The code parses
no version; a docking killed by a signal names that requirement.

A conformer search is reused only when the one in `crest/<name>` is the search
this plan would derive now: the partner's own geometry, its charge and
multiplicity, the runtype, both levels, the quick flag, the solvent and any
constraints file all have to match. A matching finished search is left alone
and the plan says what it found (`crest/A: reused · 7 conformers · lowest
… Eh · spread … kJ/mol · CREST …`), which `--status` prints again later from
the search's own files; a matching unfinished search is resumed, not derived
again. When one field differs the plan stops before anything runs, in one
line naming the field, the recorded value and the current one: a changed
partner or setting needs `--refresh-crest A`, which moves the old search to
`crest/A.1` and derives a fresh one. `--crest-floor N` declares the fewest
conformers a search must hold: a reused search below it is refused, naming
both numbers, while a search that has just finished below it is marked
`crest/A: below floor · 7 conformers, floor 20` and the plan goes on, because
the hours are already spent. CREST is then waited on in one-hour chunks with
one progress line per chunk and no total cap, so a long search is never cut
off: the plan ends the moment the process is gone.

## The scans and the saddle

`orcamon explore FOLDER --ts [--no-irc]` runs every planned scan. A scan's
highest frame is a **TS guess** when it is neither the first nor the last
point; a profile highest at either end gives none, and a Candidate with none
reads `no peak`, never barrierless. A guess runs **TS-active OptTS** and then
**full OptTS** (both `OptTS Freq`, `Calc_Hess true`, `MaxIter 300`); the full
stage has no active-atom limit. `chain.gate` reads the full stage: exactly one
imaginary mode of 50 cm⁻¹ or more, softer ones allowed, and it moves the set.
Saddles within 0.4 kJ/mol and 5 cm⁻¹ across the pair are one. Each distinct
saddle gets one IRC (`MaxIter 50`, both directions, the TS Hessian,
`DE_Init_Displ 0.1`), and both ends are minimised with `xtb --opt tight`
before their bond graphs are read. That reaction is a **first step** when the
partners are at one end. `--no-irc` stops at the merge and marks its saddles
**unverified**.

A **verified** saddle has both IRC ends minimised and identified. `orcamon
changes JOB --against SET` reads a job's bond graph against a set when the
person asks. A **hit** is
a verified saddle whose reaction is the set of any Candidate whose guess is
that saddle -- its scan's answer or a guess the merge folded into it -- up to
symmetry. A
saddle whose end loses a lone H atom is listed under `H atom lost` and left
out of the reactions. A same-graph reaction is counted and marked.

A Candidate whose scans all finished without a guess reads `no peak`; one
waiting on a scan reads `scans waiting`; one whose guesses all died reads
`job failed`, while a job still running reads `running` and one the run
stopped reads `stopped`, which the next `--ts` reruns.

Each tier skips finished work, so a cut exploration resumes where it stopped.
A refused or failed job ends only its own guess. A failed IRC retries on the
next `--ts`, and a stopped run's table shows what finished. Lowering
`--starts`, lowering the ceiling or narrowing the region drops the planned
scans that have not finished and are no longer wanted, and keeps what already
found. A wider region or more `--starts` runs only the scans and guesses it
does not already hold, and the plan's counts say so.

## Reading the table

`explore.md` is the one summary of the Reaction folder, rewritten by every
tier. Every energy in it is kJ/mol. It opens with the funnel
`Candidates → stable → under the ceiling → poses → scans → TS guesses → gate passed → distinct saddles → verified`,
the barriers (`E(TS) − E(RC)` from the xtb-minimised ends, and each height
`E(TS) − E(separated partners)`), and the reactions. ΔG‡ appears only if an
ORCA `Opt Freq` ran; the route itself never runs one.

Each reaction is headed by its bond changes, its lowest height, `first step`,
`same graph` and `hit` or `not the set's reaction`. Every saddle is listed
with its Candidate, height, IRC-local barrier, the ends' electronic energies,
every imaginary mode, whether it is verified, and its reaction. Under
`Unverified saddles (--no-irc)`, `H atom lost` and `No change of bonds` are
the saddles that section names. `## Reactions seen while docking` lists a
pose that reacted before a scan, once per reaction, as `barrierless`.
`## Known limits` closes the file with the list below.

Every height and IRC-local barrier is a starting point for a refinement, not
a result: name `ts-multilevel.md`, a DFT `OptTS Freq` derived from the seed
TS, and `barrier.md`'s single points on the existing IRC ends as the routes,
and start none unless the person asks. The table holds facts only; put your
interpretation in the conversation, since the next tier rewrites the file.

## Cores, and what is written

At most `max(1, cores // 2)` jobs run at once, each with two threads
(`OMP_NUM_THREADS=2`, `MKL_NUM_THREADS=2`, `OMP_STACKSIZE=1G`, and ORCA
`%pal nprocs 2`; a lone core gets one thread and no `%pal`). Scans finish
before any OptTS, and gate results before any IRC. Docking, CREST and the
reference use all cores, one job at a time. `--cores N` caps the count.

Every job is an ordinary folder the TUI shows, so the person can read the
work. The Reaction folder holds the partner jobs under `partners/`;
`candidates.json`; `crest/A` and `crest/B`, a flexible partner's conformer
search and the ensemble it found; `dock/`, with the guest's `g<N>` and the
host's `h<N>` poses and the `request.json` the plan asked for; `plan.json`;
each Candidate's `c<N>/set.json`; `scans/<name>/` (its scan, both OptTS
stages, one IRC and both minimised ends); `reference.json`; `timings.jsonl`
once `--ts` starts a scan; and `explore.md`.

## Known limits

- A reaction forming three bonds has no set. R76 and R82 are missed, at
  unknown height. R80 and R81 are not found by this route either, and R101
  has a set but is not reached from the partners.
- +150 is an xtb height for choosing what to look at, not a chemical barrier.
- A clean result means not found in this search, not ruled out.
- Charged pairs have never been run on this route. All measurements are on
  neutral singlets.
- The conformer search takes hours on a large partner.
- A reused ensemble is only what that search found: its conformer count and
  energy window are the search's, not a promise about the whole
  conformational space.
- The 10-conformer default is chosen for cost, not proven.

## When the person already knows the reaction

A given product keeps only the Candidates that make it: run
`orcamon propose partners/PARTNER_A partners/PARTNER_B --enumerate --product 'PRODUCT_SMILES'`.
Its `starts` defaults to 2; `--starts N` overrides it. The bounds rise to the
smallest set that reaches the product, up to `--max-changes`; a product beyond
that is refused with its count, and the Candidates are ranked fewest changes
first. The consent points are the same, and the screen runs on those
Candidates only.

A given mapped reaction is the one Candidate:
`orcamon propose partners/PARTNER_A partners/PARTNER_B --enumerate --mapped REACTION`,
with both sides' atoms mapped. Its `starts` also defaults to 2, and an
explicit `--starts` wins. The exploration then has one consent point, and the
screen runs on that one Candidate.
