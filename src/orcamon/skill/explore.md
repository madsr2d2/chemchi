# Exploring one molecule or two partners

## Contents

- What this tool is
- The workflow
- One molecule or two partners
- Present the partners
- Enumerate
- The consent points
- The screen
- The plan
- The start rule and duplicates
- The scans and the saddle
- Reading the table
- Cores, and what is written
- Known limits
- When the person already knows the reaction

## What this tool is

Fast, steerable generation of real GFN2 saddles and their reactions for one
pair, as a starting point for higher-level work; a one-molecule reaction uses
the same workflow. It does not claim reliable barriers or completeness. A run
reports the saddles it found and their IRC ends. A Bond-change set only
prompts scans, and a reaction a run did not find has not been ruled out. Some
saddles will not hold up at a higher level, which is accepted as the price of
the speed.

The canonical command prose is `orcamon explore --help` and each command's `--help`.

## The workflow

Given two partners or one molecule and no product, explore every reaction it
could undergo within bounds the person sets. orcamon enumerates the
**Candidates** (its Bond-change sets), screens each one's product cheaply,
builds the Start pool, plans the scans, and runs the scans and their saddles.
The result is one table of the reactions the IRCs observed, each with every
distinct saddle that reached it and its **Seed set**.

Every question here is the person's. The agent proposes the structures, the
bounds, the Search region and the answers; the person confirms or changes
them. Ask each through the ask-user widget, with options and your
recommendation. Do not start a tier the person has not approved.

The reaction coordinate is the **Bond-change set**: every bond the step forms
or breaks, between the partners or within either, or within the one molecule.
The workflow has four tiers, one command each, run from inside the Reaction
folder:

- `--screen` optimises each Candidate's product at GFN2, in the run's
  solvent, and records whether it held its bond graph and its reaction energy;
- `--plan` builds the Start pool (a conformer search where one is needed, the
  docking for two partners), makes the reference, re-marks the ceiling and
  writes `plan.json`: the poses, the planned one-bond, concerted and
  proton-transfer scans, and the Nested fallback's bound. It starts no ORCA
  job;
- `--ts` runs the planned scans, both OptTS stages, the gate, the merge and
  one IRC per distinct saddle. A folder with no `plan.json` gets the planning
  tier's steps first;
- `--status` prints where the folder stands and starts no job.

Every tier that runs work rewrites `explore.md` from what the folder holds;
`--status` reports without rewriting it, so a stale table stays stale until
the next tier. A later tier rewrites it, so a `--screen` or `--plan` run
again in a folder holding saddles still lists them.

## One molecule or two partners

One molecule is a **Unimolecular reaction** run: a rearrangement, elimination,
ring opening, sigmatropic shift or dissociation. It goes through the same
bounds, Search region, solvent, screen, ceiling and consent points as two
partners, with these differences:

- its **Start pool** is its own conformers, never a docking: `crest/A`'s own
  conformers for a flexible molecule, an RDKit ETKDG ensemble of 10 under
  `conf/` for a rigid one, or the finished search `--pool DIR` names, copied
  in as a **Supplied pool**;
- its enumeration has no between-partners rule, and a set that forms no bond
  is allowed;
- its charge and multiplicity are its own job input's (a multilayer job's
  total layer), not a partner sum; a job that states no charge is refused;
- `--mapped` and `--product` stay two-partner; a one-molecule mapped reaction
  is a follow-up;
- the plan prints one pool line instead of a docking line, and the reference
  is the pool's lowest conformer.

A molecule is flexible when `orcamon sites` says so: it has at least one
strict rotatable bond or a flexible ring. A flexible molecule needs one
conformer search, `crest/A`, through the same identity and consent as a
partner's; a rigid one starts no search and asks for no search approval.

**A supplied pool.** When the person already has a finished CREST search of
the same molecule — an older run, or one made elsewhere — `explore FOLDER
--plan --pool DIR` uses its conformers instead of starting a search. They are
copied to `pool/conformers.xyz`, `pool/provenance.json` records the search,
its recipe, the file's digest and the reason its identity reads or does not,
and every line says they are supplied rather than the plan's own search:
`pool: supplied · 84 conformers · lowest … Eh · from 2_crest_rc (nci-mtd, not
this plan's search)`. No search runs, so no `--crest-ok` is asked and no
CREST is needed; `--crest-ok`, `--crest-floor` and `--refresh-crest` beside it
are refused, because they would name a search that never starts. A search of
another molecule is refused, naming both formulae. The barrier is then
measured from the supplied pool's lowest conformer, so say which conformer
that is; it need not be the one an earlier production run started from.


## Present the partners

This step confirms the molecules. It takes two turns, a show and a proposal,
with nothing run between them: no `ls`, no `connectivity`, no reading back
what you wrote. The structures only need to be recognisable; the conformer
search comes later.

For one molecule there is one partner, A, and one draft. Write its SMILES
yourself, with no atom-map numbers, and run `mkdir -p MOLECULE/partners &&
cd MOLECULE && orcamon new --smiles 'SMILES' --no-focus --draft partners/A &&
orcamon sites partners/A; orcamon focus partners/A`. The same rules below
apply to that one molecule.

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

Run `orcamon propose partners/PARTNER_A partners/PARTNER_B --enumerate --atoms ...`
for two partners, or `orcamon propose partners/A --enumerate --atoms ...` for
one molecule. It writes `candidates.json` in the reaction folder and prints
the count with the Search region. With a region it enumerates only that
region, so there is no whole-space total. The bounds are `--max-form`
(default 2), `--max-break` (default 3) and `--max-changes` (default 5); ask
the person for all three, with the defaults recommended, and show the count
before anything computes. Raise `--max-break` to 3 when a concerted insertion
is plausible: O-insertion into a C–H by a dioxirane needs 3. Two partners keep
one Candidate per symmetry class; one molecule keeps every image, ranked by
changed atoms, and prints `candidates: N · symmetry images: M` (two partners
print the count alone). A charge-separated product is refused, and
`pruned: N charge-separated` follows the count; a given `--product` or
`--mapped` is still found.

One molecule uses the same bounds with no between-partners rule: a set may
form no bond, and `--max-form 0` is allowed for dissociations and
electrocyclic openings. A region's pairs are generated inside the molecule
first, not filtered out of every pair. Its charge is the job input's own (a
multilayer job's total layer); a job that states no charge is refused, naming
it. Without a region, a run above 1,000 non-bond pairs is refused with the
exact count and `--atoms`; a region of any size is allowed and every
Candidate under the ceiling is searched. When the screen's time estimate is
long, recommend a Search region around the atoms the person expects to react:
a molecule of ten heavy atoms can hold tens of thousands of Candidates.
`--mapped` and `--product` stay two-partner: a one-molecule mapped
reaction is a follow-up.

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
   stereocentre costs one optimisation per form. For one molecule, say that
   its charge is its own job input's and name a job that states none, rather
   than reading it as neutral; a regionless run above 1,000 non-bond pairs is
   refused with the count, not a wall-clock estimate.
2. **The conformer search**, only when a CREST search will run: before
   `--plan` derives and runs CREST on a flexible partner or a flexible one
   molecule. Name each flexible partner, its atom count, the levels the
   search runs at (GFN2 optimisation on GFN-FF dynamics, quick mode) and the
   solvent; say that a large partner's search takes hours, and claim no
   wall-clock estimate. The plan itself prints the same settings when it
   stops for consent: `--crest-ok A`, `--crest-ok B` or `--crest-ok all` is
   the acceptance, recorded beside the plan, so a resume neither asks again
   nor escalates to a more expensive search. A changed partner, solvent,
   charge, multiplicity, runtype, level, quick flag or constraints file asks
   again; a finished search with the same identity is reused and asks
   nothing. `--refresh-crest A` re-runs a search on purpose, and
   `--crest-floor N` declares the fewest conformers the person will accept.
   A rigid one molecule starts no search: state its `conf/` RDKit ensemble
   and ask for no search approval. A supplied pool starts no search either:
   state the search it came from on the plan's own line and ask for no
   approval. A one-molecule folder has one search, A:
   `--crest-ok B` and `--refresh-crest B` are usage errors naming A. Ask this
   approval once per search, never again on a resume.
3. **The plan's counts**, after `--plan`. It prints how many poses, one-bond
   scans, concerted scans and proton-transfer scans the run will make, the
   Nested fallback's upper bound, and how many are new. The person approves
   that count before any ORCA job starts. `--starts N`
   (default 2, or 3 for one molecule) sets how many of a Candidate's closest
   distinct poses it scans; `--poses N` sets the docking's `--nfinal`
   (default 15) and `--conformers N` the conformers docked per flexible
   partner (default 10). Both are two-partner settings: a one-molecule plan
   reads its pool directly and docks nothing.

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
`reference.json` exists. For one molecule, before `reference.json`, the screen
optimises the molecule from its job geometry at GFN2 and uses that as the
partner energy; the reference replaces it at `--plan`. A one-molecule screen
needs no `new: smiles`. A product that rearranges under optimisation is
unstable: the route never spends time on a product the level cannot hold.
The screen runs in a temporary folder and writes no job. It prints the
ceiling counts, and says to run `--plan` for the pool, poses and scans.

## The plan

`orcamon explore FOLDER --plan [--ceiling KJ] [--starts N] [--poses N]
[--conformers N] [--crest-ok A|B|all] [--crest-floor N]
[--refresh-crest A|B|all]` builds the Start pool, makes `reference.json`,
re-marks the ceiling against it and writes `plan.json`. It starts no ORCA job.

For two partners it runs CREST on each flexible partner, then docks both
partners' chosen conformers with `xtb dock --gfn2` in the run's solvent under
`dock/g<N>/` (guest) and `dock/h<N>/` (host). Each flexible partner's chosen
conformers dock against the other partner's lowest: N from each side, with
the two-lowest pair run once. `--conformers N` caps the conformers per
partner at 10 by default and spreads them evenly through the energy-sorted
list, first to last. The docking gives the **Start pool**; each Candidate
scans from its `--starts` closest distinct poses of that pool, and the poses
are taken from different docked conformers while another conformer has one
left. A rigid partner has no search; a host without CREST can plan it.

For one molecule there is no docking. A flexible molecule's Start pool is its
one `crest/A` search's own conformers, read directly and not re-optimised; a
rigid molecule's is an RDKit ETKDG ensemble of 10, each optimised at GFN2
under `conf/`, and a member whose optimisation changes the molecule's bond
graph is not a pool member. A supplied pool is that search's conformers when
the folder already had them copied in, or `--pool DIR` copies them now. The
plan prints one pool line, `pool: conf · 10 members · lowest … Eh` for a
rigid molecule, `crest/A`'s reuse line for a flexible one, or the supplied
line above, and writes no `dock` line. A flexible plan resolves xtb and
CREST; a rigid or supplied-pool plan resolves xtb only. The reference is the
pool's lowest conformer, and `plan.json`'s `pool` key is `{"source":
"conf"}`, `{"source": "crest/A"}` or `{"source": "supplied"}`. `--poses`,
`--conformers` and the docking's request belong to two partners.

The plan shows the poses and each Candidate's planned scans:

- **one-bond scan**: xtb `$scan` of one changed bond from the pose's distance
  to its target, formed bonds to the covalent sum and broken bonds to 1.6
  times it. A breaking bond to hydrogen is not scanned. A pose and bond is
  scanned once; every Candidate whose own changed bonds include that bond
  shares the scan, and it answers to the first in rank order that planned it.
- **concerted scan**: xtb `$scan mode=concerted` over all of a charge-free
  Candidate's changed bonds at once, once per pose and distinct bond list. It
  is charge-free when its product's charge separation does not exceed the
  partners' own: an anion keeping its −1 or a bonded opposite pair (CO, an
  N-oxide) qualifies, an ion pair or remote zwitterion does not. A Candidate
  whose changed bond list is that list shares the scan. A charged Candidate
  gets none unless `--charged-concerted` is given, and is listed when skipped,
  with `charged, no concerted/nested scan`.
- **proton-transfer scan**: xtb `$scan` for a Candidate whose step breaks a
  bond to H and forms one from the same H while a heavy bond changes. One
  changed heavy bond is held at the nearest frame of its One-bond scan near
  the TS separation (the covalent sum plus 0.3, 0.5 or 0.7 A), while the
  transferring H moves from its donor to its acceptor. It replaces that
  Candidate's Concerted scan; a pose, transferring H and held separation is
  one shared scan, and its highest interior frame is the TS guess. A charged
  Candidate may get one.
- **nested scan**: after the first pass's IRCs, a Candidate with at least two
  changed heavy-atom bonds and no verified saddle of its own gets one held
  bond (the one whose One-bond scan has no interior peak, or ends highest),
  the next changed heavy bond scanned and the rest relaxed. It runs once, at
  no more than the plan's `nested_bound`, and never under `--no-irc`.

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
off: the plan ends the moment the process is gone. A one-molecule flexible
molecule has only `crest/A`; a different identity is refused by the same
mismatch line, and `--refresh-crest A` archives the old search as
`crest/A.1` and runs a fresh one.

## The start rule and duplicates

The same shortlist and duplicate rule apply to one molecule and to two
partners. A Candidate whose set forms a bond shortlists the 3 lowest sums of
the forming bonds' distances in the pool, ties by energy; a set that forms no
bond shortlists the 3 lowest energies. `--starts N` overrides the count: the
default is 3 for one molecule and 2 for two partners. Both go through the
same scans; the Aligned stage does not exist for either, because the plan's
scans are the start (ADR 0024).

A one-molecule set is read on the atoms it names: its pool — `crest/A`, its
`conf/` ensemble or a supplied search — is in the molecule's own atom order.
The enumeration proposes each symmetry image as its own Candidate, so a
region's atoms are the atoms scanned, each with its own rank and scans, and a
later image is marked `· symmetry image of cN` in `--status` and the route
table's `cN (symmetry image of cM)`.

Two starts are one, and two Candidates are duplicates, at the same
thresholds for one molecule and for two: energies within 0.4 kJ/mol and
sorted heavy-atom distances agreeing within 0.15 Å. For two partners those
distances are partner-to-partner contacts; for one molecule they are every
heavy-atom distance inside the molecule, per element pair, so a differently
shaped conformer is kept even at the same energy.

## The scans and the saddle

`orcamon explore FOLDER --ts [--no-irc]` runs every planned scan. A scan's
highest frame is a **TS guess** when it is neither the first nor the last
point; a profile highest at either end gives none, and a Candidate with none
reads `no peak`, never barrierless. Each guess runs two OptTS stages, both
`OptTS Freq` and `Calc_Hess true`; each follows the lowest eigenvector of a
numerical Hessian at its own starting geometry, so where a stage starts
decides which saddle it reaches. The first stage's `MaxIter` is 100 and the
second's 300.

- **TS-active OptTS** starts from the guess and passes `TS_Active_Atoms` over
  the answering Candidate's changed atoms. ORCA widens its bond detection for
  those atoms and their neighbours, so a forming bond longer than a normal one
  becomes an internal coordinate instead of a non-bonded contact, and the
  stage's Hessian is taken over those atoms only (`%freq Hybrid_Hess { … }
  end`). The host's soft modes therefore never enter its curvature, and it
  costs a fraction of a full Hessian. That surface is a modified one (an
  Almloef model Hessian for the rest) and its in-job `Freq` is silently
  skipped: the stage is a **guess**, never a saddle, and it prints no
  `VIBRATIONAL FREQUENCIES` block. It stops at 100 cycles, because a guess
  still running then is a failed one.
- **full OptTS** starts from the TS-active stage's final geometry with no
  active-atom limit and takes the exact Hessian of every atom, so its saddle
  is a saddle of the whole molecule rather than of the chosen bonds. The gate
  and the IRC read this stage, and only its frequencies are quoted.

A TS-active stage that ran out of cycles is no guess: its last geometry can be
the product, so the full stage starts from the scan's top frame instead and
the run's notes say so.

A full stage that refines a saddle the TS-active stage found elsewhere fails
the gate (`gate failed`): that says no admissible saddle came from this
guess, not that the reaction has no barrier. `chain.gate` reads the full
stage: exactly one imaginary mode of 50 cm⁻¹ or more, softer ones allowed,
and it moves the set. Saddles within 0.4 kJ/mol and 5 cm⁻¹ across the pair
are one. Each distinct saddle gets one IRC (`MaxIter 50`, both directions,
the TS Hessian, `DE_Init_Displ 0.1`), and both ends are minimised with
`xtb --opt tight` before their bond graphs are read. That reaction is a
**first step** when the partners are at one end. `--no-irc` stops at the
merge and marks its saddles **unverified**.

A **verified** saddle has both IRC ends minimised and identified. `orcamon
changes JOB --against SET` reads a job's bond graph against a set when the
person asks. A **hit** is
a verified saddle whose reaction is the set of any Candidate whose guess is
that saddle -- its scan's answer or a guess the merge folded into it -- up to
symmetry. A
saddle whose end loses a lone H atom is listed under `H atom lost` and left
out of the reactions. A same-graph reaction is counted and marked.

A Candidate whose scans all finished without a guess reads `no peak`; one
waiting on a scan reads `scans waiting`, or `proton-transfer scan waiting`
when only Proton-transfer scans are unfinished; a Candidate whose first pass
found no saddle of its own and has a pending Nested scan reads `nested scan
waiting`. One whose guesses all died reads `job failed`, while a job still
running reads `running` and one the run stopped reads `stopped`, which the
next `--ts` reruns. The saddle table's `scan` column and the seed set name
each saddle's kind.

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
once `--ts` starts a scan; and `explore.md`. A one-molecule folder has
`partners/A`; a flexible one's search is `crest/A`, a rigid one's members
are `conf/<N>/`, and a supplied pool is `pool/conformers.xyz` with its
`pool/provenance.json`, with no `dock/`; its `request.json` sits in the folder.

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
- A one-molecule entry is a Unimolecular reaction; its pool is its conformers,
  so a rigid molecule's `conf/` ensemble is only as good as RDKit's embedding,
  a flexible one's `crest/A` search is the same hours as a partner's, and a
  supplied pool is only as good as the search it was copied from.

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
screen runs on that one Candidate. `--mapped` and `--product` stay
two-partner; a one-molecule mapped reaction is a follow-up.
