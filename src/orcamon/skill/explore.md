# Exploring one molecule or two partners

## Contents

- The short path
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

## The short path

Make the Reaction folder and its `partners/` first and run every command from
inside it, where `FOLDER` is `.`; the reference below owns each rule in full.
**One molecule** (a Unimolecular reaction; `## One molecule or two partners`):
```sh sequence
mkdir -p REACTION/partners && cd REACTION
orcamon new --smiles 'SMILES' --no-focus --draft partners/A
orcamon sites partners/A
orcamon propose partners/A --enumerate --atoms ...
orcamon explore FOLDER --screen --solvent NAME
orcamon explore FOLDER --status
```
**Two partners** (`## Present the partners`), the same commands in this order:
```sh sequence
mkdir -p REACTION/partners && cd REACTION
orcamon new --smiles 'SMILES_A' --no-focus --draft partners/PARTNER_A
orcamon new --smiles 'SMILES_B' --no-focus --draft partners/PARTNER_B
orcamon sites partners/PARTNER_A
orcamon sites partners/PARTNER_B
orcamon propose partners/PARTNER_A partners/PARTNER_B --enumerate --atoms ...
orcamon explore FOLDER --screen --solvent NAME
orcamon explore FOLDER --status
```
**The three consents**, each before the tier it gates, in `The consent points`:
**the bounds, the Search region and the solvent** before the enumeration and the
screen; **the conformer search** before `orcamon explore FOLDER --plan` derives CREST on
a flexible partner or molecule; **the plan's counts** after `--plan`, before
`orcamon explore FOLDER --ts` or any ORCA job starts.

## What this tool is

Fast, steerable generation of real GFN2 saddles and their reactions for one pair, as a
starting point for higher-level work; a one-molecule reaction uses the same workflow. It
does not claim reliable barriers or completeness. A run reports the saddles it found and
their IRC ends. A Bond-change set only prompts scans, and a reaction a run did not find
has not been ruled out. Some saddles will not hold up at a higher level, which is
accepted as the price of the speed. The canonical command prose is
`orcamon explore --help` and each command's `--help`.

## The workflow

Given two partners or one molecule and no product, explore every reaction it could
undergo within bounds the person sets. orcamon enumerates the **Candidates** (its
Bond-change sets), screens each one's product cheaply, builds the Start pool, plans the
scans, and runs the scans and their saddles. The result is one table of the reactions
the IRCs observed, each with every distinct saddle that reached it and its **Seed set**.

Every question here is the person's. The agent proposes the structures, the bounds, the
Search region and the answers; the person confirms or changes them. Ask each through the
ask-user widget, with options and your recommendation. Do not start a tier the person
has not approved.

The reaction coordinate is the **Bond-change set**: every bond the step forms or breaks,
between the partners or within either, or within the one molecule. The workflow has four
tiers, one command each, run from inside the Reaction folder:

- `--screen` optimises each Candidate's product at GFN2, in the run's solvent, and
  records whether it held its bond graph and its reaction energy;
- `--plan` builds the Start pool (a conformer search where one is needed, the docking
  for two partners), makes the reference, re-marks the ceiling and writes `plan.json`:
  the poses, the planned one-bond, concerted and proton-transfer scans and the Nested
  bound. It starts no ORCA job;
- `--ts` runs the planned scans, both OptTS stages, the gate, the merge and one IRC per
  distinct saddle. A folder with no `plan.json` gets the planning tier's steps first;
- `--status` prints where the folder stands and starts no job: the findings, then `N
  more Candidates with nothing to report (--all)`. A row is a finding unless it reads
  `no plan`, `not planned` or `no peak` with no saddle; `--all` every row, `--json`
  every row.

Every tier that runs work rewrites `explore.md` from what the folder holds; `--status`
reports without rewriting it, so a stale table stays stale until the next tier. A later
tier rewrites it, so a `--screen` or `--plan` run again in a folder holding saddles
still lists them. A tier that runs work also takes minutes or hours: run it in the
background, where the shell wakes you when it exits, and report the result then;
`--status` answers at once and runs in place.

## One molecule or two partners

One molecule is a **Unimolecular reaction** run: a rearrangement, elimination, ring
opening, sigmatropic shift or dissociation. It goes through the same bounds, Search
region, solvent, screen, ceiling and consent points as two partners, with these
differences:

- its **Start pool** is its own conformers, never a docking: `crest/A`'s own conformers
  for a flexible molecule, an RDKit ETKDG ensemble of 10 under `conf/` for a rigid one,
  or the finished search `--pool DIR` names, copied in as a **Supplied pool**;
- its enumeration has no between-partners rule, and a set that forms no bond is allowed;
- its charge and multiplicity are its own job input's (a multilayer job's total layer),
  not a partner sum; a job that states no charge is refused;
- `--mapped` and `--product` stay two-partner; a one-molecule mapped reaction is a
  follow-up;
- the plan prints one pool line instead of a docking line, and the reference is the
  pool's lowest conformer.

A molecule is flexible when `orcamon sites` says so: it has at least one strict
rotatable bond or a flexible ring. A flexible molecule needs one conformer search,
`crest/A`, through the same identity and consent as a partner's; a rigid one starts no
search and asks for no search approval.

**A supplied pool.** A finished CREST search of the same molecule — an older run, or one
made elsewhere — replaces a new search: `explore FOLDER --plan --pool DIR` copies its
conformers to `pool/conformers.xyz`, and `pool/provenance.json` records the search, its
recipe, the file's digest and the reason its identity reads or does not. Every line says
supplied rather than the plan's own search: `pool: supplied · 84 conformers · lowest …
Eh · from 2_crest_rc (nci-mtd, not this plan's search)`. No search runs, so CREST is not
needed and `--crest-ok`, `--crest-floor` and `--refresh-crest` beside it are refused. A
search of another molecule is refused, naming both formulae. The barrier is measured
from the supplied pool's lowest conformer, so say which one; it need not be the one an
earlier production run started from.

For two partners the flag names the search it replaces and repeats: `--pool B=DIR`
(`--pool A=DIR` for the other), and a bare `--pool DIR` is refused naming
`PARTNER=DIR`. That partner's conformers go under `pool/<name>/` and are docked,
so no search runs for it and its crest flags are refused; its line is `pool B:
supplied · …` and `--status` prints one per supplied partner. The Start pool and
the docking's lowest pose stay the docking's: the pool changes what docks, not
where a Candidate starts, and it supplies that partner's `reference.json` entry.

## Present the partners

This step confirms the molecules. It takes two turns, a show and a proposal, with
nothing run between them: no `ls`, no `connectivity`, no reading back what you wrote.
The structures only need to be recognisable; the conformer search comes later.

For one molecule there is one partner, A, and one draft: write its SMILES yourself, with
no atom-map numbers, and run `mkdir -p MOLECULE/partners && cd MOLECULE && orcamon new
--smiles 'SMILES' --no-focus --draft partners/A && orcamon sites partners/A; orcamon
focus partners/A`. The rules below apply to it.

**Turn 1: show.** Write each partner's SMILES yourself, one molecule each, with no
atom-map numbers. The SMILES is where your choices live: the protonation state at the
project's conditions, the tautomer, and the stereochemistry the person named or the
common form. Use a job in the root instead only when the person points at one. Then run
one command line:
`mkdir -p PARTNER_A-PARTNER_B/partners && cd PARTNER_A-PARTNER_B && orcamon new --smiles 'SMILES_A' --no-focus --draft partners/PARTNER_A && orcamon new --smiles 'SMILES_B' --no-focus --draft partners/PARTNER_B && orcamon sites partners/PARTNER_A && orcamon sites partners/PARTNER_B; orcamon focus partners/PARTNER_A --beside partners/PARTNER_B`. `orcamon focus` comes last, after a `;`, so the sites are
listed even when there is no TUI. Run every later command from inside
`PARTNER_A-PARTNER_B`.

`orcamon new` embeds the SMILES with RDKit, cleans it with MMFF, and takes the charge
and multiplicity from it. It refuses an unassigned stereocentre; assign one and say
which. When it reports another tautomer, remember that RDKit's canonical tautomer is a
convention, not a stability prediction. Keep yours unless the chemistry says otherwise,
and say why in your next message. Do the same when the multiplicity is not the one you
meant. Never write coordinates yourself. A partner a SMILES describes badly, such as a
metal complex or a macrocycle whose ring shape matters, comes from a structure file the
person gives, with `orcamon new FILE --charge C --mult M --draft partners/PARTNER`.

These two drafts are the only files written before the first consent, and they are never
run; the enumeration starts from them. `orcamon sites`'s xtb calculation is analysis,
not a job.

**Turn 2: propose the Search region.** A weak nucleophile (a neutral alcohol or ether O)
needs deprotonation or activation this workflow never does: prefer a strong one, or run
`sites` on the deprotonated protomer. A **Search region** is a list of partner atoms,
each as a partner letter and a 0-based number (`a3 b5`); it keeps a large molecule's
search small, and a marked heavy atom brings its own hydrogens. Start with the atoms you
suspect and widen later if the result is thin: a wider region means rerunning `propose`
and the screen before `--plan`, and only the new scans run.

Show the region with `orcamon focus partners/PARTNER_A --beside partners/PARTNER_B
--atoms ATOM_I --beside-atoms ATOM_J`: it turns the two picked atoms face to face, each
numbered in its own molecule.

## Enumerate

Run `orcamon propose partners/PARTNER_A partners/PARTNER_B --enumerate --atoms ...` for
two partners, or `orcamon propose partners/A --enumerate --atoms ...` for one molecule.
It writes `candidates.json` in the reaction folder and prints the count with the Search
region. With a region it enumerates only that region, so there is no whole-space total.
The bounds are `--max-form` (default 2), `--max-break` (default 3) and `--max-changes`
(default 5); ask the person for all three, with the defaults recommended, and show the
count before anything computes. Raise `--max-break` to 3 when a concerted insertion is
plausible: O-insertion into a C–H by a dioxirane needs 3. Two partners keep one
Candidate per symmetry class; one molecule keeps every image, ranked by changed atoms,
and prints `candidates: N · symmetry images: M` (two partners print the count alone). A
charge-separated product is refused, and `pruned: N charge-separated` follows the count;
a given `--product` or `--mapped` is still found.

One molecule uses the same bounds with no between-partners rule: a set may form no bond,
and `--max-form 0` is allowed for dissociations and electrocyclic openings. A region's
pairs are generated inside the molecule first, not filtered out of every pair. Its
charge is the job input's own (a multilayer job's total layer); a job that states none
is refused, naming it. Without a region, a run above 1,000 non-bond pairs is refused
with the exact count and `--atoms`; a region of any size is allowed and every Candidate
under the ceiling is searched. When the screen's time estimate is long, recommend a
Search region around the atoms the person expects to react: ten heavy atoms can hold
tens of thousands of Candidates. `--mapped` and `--product` stay two-partner.

A Candidate is a valid molecule only when RDKit's bond-order assignment and sanitisation
accept its product, so the count is already the chemically possible one. `--pick N
--candidates candidates.json --out cN/set.json` shows Candidate N as a set file.

## The consent points

The person's three approvals are:

1. **The bounds, the Search region and the solvent**, before the enumeration and the
   screen. Ask for the bounds and the region, then for the solvent: an ALPB solvent, or
   gas phase. There is no default solvent; every energy that follows is in the medium
   the person names. `--screen` records it. The screen's estimated time is 0.21
   core-seconds per distinct product species, from the measured set; say how many
   species the Candidates hold and how long that is on the machine's cores. A species
   with an open stereocentre costs one optimisation per form. For one molecule, say that
   its charge is its own job input's and name a job that states none, rather than
   reading it as neutral; a regionless run above 1,000 non-bond pairs is refused with
   the count, not a wall-clock estimate.
2. **The conformer search**, only when a CREST search will run: before `--plan` derives
   and runs CREST on a flexible partner or a flexible one molecule. Name each flexible
   partner, its atom count, the levels (GFN2 optimisation on GFN-FF dynamics, quick
   mode) and the solvent; say a large partner's search takes hours, claim no estimate.
   The plan prints the settings when it stops for consent: `--crest-ok A`, `--crest-ok B`
   or `--crest-ok all` is the acceptance, recorded beside the plan, so a resume neither
   asks again nor escalates. [The plan](#the-plan) says when a search is reused and when
   a change asks again, and carries `--refresh-crest` and `--crest-floor`. A rigid one
   molecule starts no search: state its `conf/` RDKit ensemble and ask for no approval.
   A supplied pool starts no search either: state the search it came from and which
   partner it supplies, and ask for no approval. A one-molecule folder has one search,
   A: `--crest-ok B` and `--refresh-crest B` are usage errors naming A. Ask this approval
   once per search, never again on a resume.
3. **The plan's counts**, after `--plan`: how many poses, one-bond, concerted and
   proton-transfer scans the run will make, the Nested bound, and how many are new,
   which the person approves before any ORCA job starts. `--starts N` (default 2, or 3
   for one molecule) sets how many of a Candidate's closest distinct poses it scans;
   `--poses N` sets the docking's `--nfinal`, whose default and point rules are in
   `docking.md`, and `--conformers N` the conformers docked per flexible partner
   (default 10). Both are two-partner settings; a one-molecule plan docks nothing.

A Candidate above the ceiling stays marked `above_ceiling` in `candidates.json` and is
never scanned or deleted: releasing it needs no rerun. Once `reference.json` exists a
Candidate near the line can cross it; the plan names it, it reads `above the ceiling`
with no scan, and `--ts --ceiling X` releases it. An open-shell product is kept and
marked but not run unless the screen allowed it.

## The screen

`orcamon explore FOLDER --screen --solvent NAME` (or `--solvent none`) optimises every
distinct product molecule with GFN2 in the run's solvent and records, for each
Candidate, whether the product held its bond graph (`stable`), its product energy in
kJ/mol (products minus partners, at the same level and solvent), whether it is above the
ceiling, and whether it is open-shell. A product whose SMILES leaves a stereocentre open
is optimised as each stereoisomer, and the lowest form that holds its bonds is recorded.
`candidates.json` keeps every stored energy and the ceiling in kJ/mol, and a reaction
energy is taken against the screen's partner sum until `reference.json` exists. For one
molecule, before `reference.json`, the screen optimises the molecule from its job
geometry at GFN2 and uses that as the partner energy, which the reference replaces at
`--plan`. A one-molecule screen needs no `new: smiles`. A product that rearranges under
optimisation is unstable: the route never spends time on it. The screen runs in a temporary
folder and writes no job. It prints the ceiling counts, and says to run `--plan` for the
pool, poses and scans. A long screen prints `explore --screen: embedded N of M products` on
standard error, and a product that cannot be embedded within its budget counts as unstable.

## The plan

`orcamon explore FOLDER --plan [--ceiling KJ] [--starts N] [--poses N] [--conformers N]
[--pool DIR|PARTNER=DIR] [--crest-ok A|B|all] [--crest-floor N] [--refresh-crest A|B|all]`
builds the Start pool, makes `reference.json`, re-marks the ceiling against it and
writes `plan.json`. It starts no ORCA job.

For two partners it runs CREST on each flexible partner that is not supplied, then
docks both partners' chosen conformers with `xtb dock --gfn2` in the run's solvent
under `dock/g<N>/` (guest) and `dock/h<N>/` (host). Each flexible partner's chosen
conformers dock against the other partner's lowest: N from each side, with the
two-lowest pair run once. `--conformers N` caps the conformers per partner at 10 by
default and spreads them evenly through the energy-sorted list, first to last. The
docking gives the **Start pool**; each Candidate scans from its `--starts` closest
distinct poses of that pool, taken from different docked conformers while another
conformer has one left. A rigid partner has no search; a host without CREST can plan
it. A supplied partner's conformers are `pool/<name>/`, and `plan.json` names each
partner's own pool (`{"B": {"source": "supplied"}, "A": {"source": "derived"}}`).

For one molecule there is no docking. A flexible molecule's Start pool is its one
`crest/A` search's own conformers, read directly and not re-optimised; a rigid
molecule's is an RDKit ETKDG ensemble of 10, each optimised at GFN2 under `conf/`, and a
member whose optimisation changes the molecule's bond graph is not a pool member. A
supplied pool is that search's conformers when the folder already had them copied in, or
`--pool DIR` copies them now. The plan prints one pool line, `pool: conf · 10 members ·
lowest … Eh` for a rigid molecule, `crest/A`'s reuse line for a flexible one, or the
supplied line above, and writes no `dock` line. A flexible plan resolves xtb and CREST;
a rigid or supplied-pool plan resolves xtb only. The reference is the pool's lowest
conformer, and `plan.json`'s `pool` key is `{"source": "conf"}`, `{"source": "crest/A"}`
or `{"source": "supplied"}`. `--poses`, `--conformers` and the docking's request belong
to two partners.

The plan shows the poses and each Candidate's planned scans:

- **one-bond scan**: xtb `$scan` of one changed bond from the pose's distance to its
  target, formed bonds to the covalent sum and broken bonds to 1.6 times it. A breaking
  bond to hydrogen is not scanned. A pose and bond is scanned once; every Candidate
  whose own changed bonds include that bond shares the scan, and it answers to the first
  in rank order that planned it.
- **concerted scan**: xtb `$scan mode=concerted` over all of a charge-free Candidate's
  changed bonds at once, once per pose and distinct bond list. It is charge-free when
  its product's charge separation does not exceed the partners' own: an anion keeping
  its −1 or a bonded opposite pair (CO, an N-oxide) qualifies, an ion pair or remote
  zwitterion does not. A Candidate whose changed bond list is that list shares the scan.
  A charged Candidate gets none unless `--charged-concerted` is given, and is listed
  when skipped, with `charged, no concerted/nested scan`.
- **proton-transfer scan**: xtb `$scan` for a Candidate whose step breaks a bond to H
  and forms one from the same H while a heavy bond changes. A changed heavy bond is held
  at its One-bond frame nearest the TS separation (covalent sum + 0.3, 0.5 or 0.7 A)
  while the H moves donor to acceptor. That frame is used only when it is still the
  pose's species: its only bond change from the pose is the held bond, and the
  transferring H is still on its donor. A nearer frame that has reacted is not used, and
  the scan starts from the pose at the held separation; the run's notes and `--status`
  name the scan and the fallback. It replaces that Candidate's Concerted scan, is
  shared by pose, H and hold, and its highest interior frame is the TS guess. A charged
  Candidate may get one.
- **nested scan**: after the first pass's IRCs, a Candidate with two or more changed
  heavy-atom bonds and no verified saddle of its own holds its most asynchronous bond,
  scans the next and relaxes the rest. Its held frame gets the same pose's species check
  as a proton-transfer scan's, without the proton; when it fails, the scan starts from
  the pose and the fallback is reported. It runs once, within the plan's
  `nested_bound`, and never under `--no-irc`.

The docking's flags, its point defaults and the xtb build it needs are in
`docking.md`; a docking killed by a signal names that requirement.

A conformer search is reused only when the one in `crest/<name>` is the search this plan
would derive now: the partner's own geometry, its charge and multiplicity, the runtype,
both levels, the quick flag, the solvent and any constraints file all have to match. A
matching finished search is left alone and the plan says what it found (`crest/A: reused
· 7 conformers · lowest … Eh · spread … kJ/mol · CREST …`), which `--status` prints
again later from the search's own files; a matching unfinished search is resumed, not
derived again. When one field differs the plan stops before anything runs, in one line
naming the field, the recorded value and the current one: a changed partner or setting
needs `--refresh-crest A`, which moves the old search to `crest/A.1` and derives a fresh
one. `--crest-floor N` declares the fewest conformers a search must hold: a reused
search below it is refused, naming both numbers, while a search that has just finished
below it is marked `crest/A: below floor · 7 conformers, floor 20` and the plan goes on,
because the hours are already spent. CREST is then waited on in one-hour chunks with one
progress line per chunk and no total cap, so a long search is never cut off: the plan
ends the moment the process is gone. A one-molecule folder has only `crest/A`, and a
different identity is refused by the same mismatch line.

## The start rule and duplicates

The same shortlist and duplicate rule apply to one molecule and two partners. A set that
forms a bond shortlists the 3 lowest sums of forming distances, ties by energy; one that
forms none the 3 lowest energies. `--starts N` overrides the count (default 3 for one
molecule, 2 for two partners). Both go through the same scans (ADR 0024).

A one-molecule set is read on the atoms it names: its pool — `crest/A`, its `conf/`
ensemble or a supplied search — is in the molecule's own atom order. The enumeration
proposes each symmetry image as its own Candidate, so a region's atoms are the atoms
scanned, each with its own rank and scans; a later image reads `· symmetry image of cN`
in a `--status` row and `cN (symmetry image of cM)` in the route table.

Two starts are one, and two Candidates are duplicates, at the same thresholds: energies
within 0.4 kJ/mol and sorted heavy-atom distances within 0.15 Å -- partner-to-partner
contacts, or every inside distance for one molecule, per element pair.

## The scans and the saddle

`orcamon explore FOLDER --ts [--no-irc]` runs every planned scan. A scan's highest frame
is a **TS guess** when it is neither the first nor the last point; a profile highest at
either end gives none, and a Candidate with none reads `no peak`, never barrierless.
Each guess runs two OptTS stages, both `OptTS Freq` and `Calc_Hess true`; each follows
the lowest eigenvector of a numerical Hessian at its own starting geometry, so where a
stage starts decides which saddle it reaches. The first stage's `MaxIter` is 100 and the
second's 300.

- **TS-active OptTS** starts from the guess and passes `TS_Active_Atoms` over the
  answering Candidate's changed atoms. ORCA widens its bond detection for those atoms
  and their neighbours, so a forming bond longer than a normal one becomes an internal
  coordinate instead of a non-bonded contact, and the Hessian is taken over those atoms
  only (`%freq Hybrid_Hess { … } end`). The host's soft modes never enter its curvature,
  and it costs a fraction of a full Hessian. That modified surface's in-job `Freq` is
  silently skipped: the stage is a **guess**, never a saddle. It stops at 100 cycles.
- **full OptTS** starts from the TS-active final geometry with no active-atom limit and
  takes the exact Hessian of every atom, so its saddle is the whole molecule's. The gate
  and IRC read this stage.

A TS-active stage that ran out of cycles is no guess: its last geometry can be the
product, so the full stage starts from the scan's top frame instead and the run's notes
say so.

A full stage that refines a saddle the TS-active stage found elsewhere fails the gate
(`gate failed`): no admissible saddle came from this guess, not that the reaction has no
barrier. `chain.gate` reads the full stage: exactly one imaginary mode of 50 cm⁻¹ or
more, softer ones allowed, and it moves the set. Saddles compare their optimised TS
energies and imaginary modes within 0.4 kJ/mol and 5 cm⁻¹; a folded guess stays named
with its modes. Each distinct saddle gets one IRC (`MaxIter 50`, both directions, the TS
Hessian, `DE_Init_Displ 0.1`), and both ends are minimised with `xtb --opt tight` before
their bond graphs are read. That reaction is a **first step** when the partners are at
one end; a saddle whose end another connected step reaches is a **later step**, and one
nothing reaches is **not connected**. `--no-irc` stops at the merge and marks its
saddles **unverified**.

A **verified** saddle has both IRC ends minimised and identified; `orcamon changes JOB
JOB_END --against SET` reads a graph against a set when asked. A **hit** is a verified
saddle whose reaction is the set of any Candidate whose guess is that saddle -- its
scan's answer or a merge fold -- up to symmetry. A saddle losing a lone H is listed
under `H atom lost`; a same-graph reaction is counted and marked.

A Candidate whose scans all finished without a guess reads `no peak`; one waiting on a
scan reads `scans waiting` or, with only Proton-transfer scans unfinished,
`proton-transfer scan waiting`; one with a pending Nested scan after a first pass with
no hit reads `nested scan waiting`. Guesses that all died read `job failed`; `running`
and `stopped` keep their precedence and the next `--ts` reruns a stopped job. The
table's `scan` column and the seed set name each saddle's kind.

Each tier skips finished work, so a cut exploration resumes where it stopped. A refused
or failed job ends only its own guess. A failed IRC retries on the next `--ts`, and a
stopped run's table shows what finished. Lowering `--starts`, lowering the ceiling or
narrowing the region drops the planned scans that have not finished and are no longer
wanted, and keeps what already found. A wider region or more `--starts` runs only the
scans and guesses it does not already hold, and the plan's counts say so.

## Reading the table

`explore.md` is the one summary of the Reaction folder, rewritten by every tier. Every
energy in it is kJ/mol. It opens with the funnel `Candidates → stable → under the
ceiling → poses → scans → TS guesses → gate passed → distinct saddles → verified`, the
barriers (`E(TS) − E(RC)` from the xtb-minimised ends, and each height `E(TS) −
E(separated partners)`), and the reactions. ΔG‡ appears only if an ORCA `Opt Freq` ran;
the route itself never runs one.

Each reaction is headed by its bond changes, its state, and `same graph` and `hit` or
`not the set's reaction`. A `first step` keeps its lowest partners-relative height; a
`Later step` or `Not connected` reaction shows its lowest IRC-local barrier and the
state instead, so no height reads as a barrier from the partners. Every saddle lists its
Candidate, `scan` kind, height, IRC-local barrier, end energies, imaginary modes,
verification and reaction; the height is blank for a Later step and a Not connected
saddle, whose IRC-local barrier is their only barrier. `Unverified saddles (--no-irc)`,
`H atom lost` and `No change of bonds` name their sections; a pose that reacted before a
scan is listed once as `barrierless`. `## Known limits` closes the file with the list below.

Every height and IRC-local barrier is a starting point, not a result: name
`ts-multilevel.md`, a DFT `OptTS Freq` from the seed TS, and `barrier.md`'s single
points as the routes, and start none unless asked. The table holds facts; put
interpretation in the conversation.

## Cores, and what is written

At most `max(1, cores // 2)` jobs run at once, each with two threads
(`OMP_NUM_THREADS=2`, `MKL_NUM_THREADS=2`, `OMP_STACKSIZE=1G`, ORCA `%pal nprocs 2`; a
lone core gets one thread and no `%pal`). Scans finish before any OptTS, gate results
before any IRC. Docking, CREST and the reference use all cores, one at a time; `--cores
N` caps the count.

Every job is an ordinary folder the TUI shows. The Reaction folder holds `partners/`;
`candidates.json`; `crest/A` and `crest/B`; `dock/` with the guest's `g<N>` and host's
`h<N>` poses and `request.json`; `plan.json`; each Candidate's `c<N>/set.json`;
`scans/<name>/` (scan, both OptTS stages, one IRC and both ends); `reference.json`;
`timings.jsonl`; and `explore.md`. A one-molecule folder has `partners/A`; a flexible
one's search is `crest/A`, a rigid one's members are `conf/<N>/`, and a supplied pool is
`pool/conformers.xyz` with `pool/provenance.json`, no `dock/`. Two partners keep `dock/`,
and a supplied partner's is `pool/<name>/` with its own `provenance.json`, not `crest`.

## Known limits

- A reaction forming three bonds has no set. R76 and R82 are missed, at unknown height.
  R80 and R81 are not found by this route either, and R101 has a set but is not reached
  from the partners.
- +150 is an xtb height for choosing what to look at, not a chemical barrier.
- A clean result means not found in this search, not ruled out.
- Charged pairs have never been run on this route. All measurements are on neutral
  singlets.
- The conformer search takes hours on a large partner.
- A reused ensemble is only what that search found, not the whole conformational space.
- The 10-conformer default is chosen for cost, not proven.
- A one-molecule entry is a Unimolecular reaction; its pool is its conformers, so a
  rigid molecule's `conf/` ensemble is only as good as RDKit's embedding, a flexible
  one's search costs the same hours, and a supplied pool is only as good as its search.

## When the person already knows the reaction

A given product keeps only the Candidates that make it: run `orcamon propose
partners/PARTNER_A partners/PARTNER_B --enumerate --product 'PRODUCT_SMILES'`. Its
`starts` defaults to 2; `--starts N` overrides it. The bounds rise to the smallest set
that reaches the product, up to `--max-changes`; a product beyond that is refused with
its count, and the Candidates are ranked fewest changes first. The consent points are
the same, and the screen runs on those Candidates only.

A given mapped reaction is the one Candidate: `orcamon propose partners/PARTNER_A
partners/PARTNER_B --enumerate --mapped REACTION`, with both sides' atoms mapped. Its
`starts` also defaults to 2, and an explicit `--starts` wins. The exploration then has
one consent point, and the screen runs on that one Candidate. `--mapped` and `--product`
stay two-partner; a one-molecule mapped reaction is a follow-up.
