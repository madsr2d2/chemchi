# The tidy pass: a canonical layout

## Contents

- The model
- Multilayer levels and QM regions
- The layout file
- The first pass: one round of questions
- Reading the root
- Keepers across passes
- The move plan
- What a pass moves
- CREST roles and evidence
- Live work stays
- Provenance and references
- Verifying the pass
- The role map
- A worked answer
- A multilayer TS branch
- What not to do

A project's root grows deep while a reaction is explored: failed attempts,
throwaway frequency checks, superseded optimizations and finished scans pile
up beside the jobs the person still needs. A **tidy pass** moves the root
toward the project's **canonical layout** while the exploration goes on, so
the settled jobs stay visible and the empty places say where the next work
goes.

A pass is judgement and explicit moves, not a command. It reads the project's
layout file, inventories the root with `orcamon`, writes a move plan, waits
for the person's explicit yes, moves, rewrites Provenance lines and references,
verifies the keepers and ends with a role map. It is not `orcamon clean`:
`clean` frees one job's scratch, while a pass archives ended jobs and never
deletes anything.

Start a pass only when the person asks for one. A pass may cover the whole
scope or only the roles the person names. You may say once, in one
sentence at the end of an answer, that a tidy looks due -- when a role has its
first passing candidate, or when archive candidates have piled up -- and not
again in that session after they decline. A pass is local only: stop when the
root is of the form `HOST:PATH` (or `ORCAMON_ROOT` names one), because `mv`
is not an orcamon command and nothing else refuses for you.

## The model

- A **tier** is a level plus a purpose: the directory that holds the roles
  sharing that level. A tier carries a default **QM region** for its roles,
  and a role may name its own; a role's effective QM region is its own, else
  its tier's. In a single-level project a tier names its level and no QM
  region, because every job runs one level.
- A **role** is a job kind plus a keeper gate inside a tier. The kinds are
  `opt`, `ts`, `irc`, `crest`, `energy` and `scan`. A role names its parent:
  the job whose chosen geometry seeds it, not merely the directory above it.
- A **keeper** is the one job that fills a role. A job promoted by a pass is a
  **provisional keeper**; it becomes a **final keeper** only when the person
  says so, and only once its parent role is final. A gate is necessary, never
  sufficient: a pass never makes a keeper final on its own.
- A role is **empty**, **provisional** or **final**. It is empty until a keeper
  fills it, provisional while its keeper is provisional, and final only when
  the person calls its keeper final. An empty role is reported, never filled by
  a near-miss or an invented job.
- A keeper is **stale** when it was seeded from a parent keeper that has since
  changed. It keeps its status but carries the flag, and it cannot become final
  until it is re-derived from the new parent or the person says the old seed
  stands.
- Everything else goes to the **exploration archive**: the directory beside
  the tiers that keeps ended jobs the layout no longer needs.

## Multilayer levels and QM regions

A single-level job runs one level: it needs no QM region and no QM2 entry
anywhere in `TREE.md`. A multilayer job -- QM/XTB, QM/MM or ONIOM -- runs each
layer at its own method, and its input names the level orcamon reports, such
as `QM/XTB B97-3c`. That is what `orcamon ls --levels` groups by, and a pass
reports it in full whatever the project calls the directory.

`TREE.md`'s Levels table decomposes each level into its layers:

    level            QM1       QM2        solvent
    QM/XTB B97-3c    B97-3c    GFN2-xTB   -

A single-level project leaves QM2 empty. Read a job's layers and QM region
with `orcamon input JOB`: its `method` line is the level, the indented
`total`/`medium` spin lines are its layers, and its `regions` line names each
atom set with its size. The `%qmmm QMAtoms` set is the job's QM region;
`%qmmm ActiveAtoms` is not -- it names the atoms the optimiser may move.

A tier's default QM region and a role's override are declared atom sets, by
ORCA's 0-based atom numbers, not counts. The move plan names the effective
QM region of every role it promotes, and the role map has a column for it, so
a multilayer keeper is never reported as a single-level job.

## The layout file

The layout lives in `TREE.md` at the orcamon root: the directory `--root` or
`ORCAMON_ROOT` names. It carries the scope, the archive's name and placement,
a Levels table (level, QM1, QM2, solvent), a Tiers table (path, level,
purpose, default QM region), a Roles table (path, kind, tier, QM region,
parent, gate, status, keeper), the naming rule, the Provenance rule and a
Record section. A single-level project leaves QM2 and every QM region empty;
those columns can be omitted. The Roles table records each role's status and
keeper; a stale keeper keeps its status and is flagged in the role map. A pass
reads the file first. With no `TREE.md`, ask before writing one at the root.

Roles and gates are the project's own. A later pass reads the file and asks
only about a role or gate that is new or has changed -- for a new role its
path, kind, tier and parent; for a changed gate its new condition -- and never
runs the first pass's six questions again. It does not interrogate the person
about what the file already answers.

## The first pass: one round of questions

On the first pass, ask all six layout questions in one round, and confirm the
two defaults in that same round rather than asking them cold:

1. **Scope**: the subdirectories the layout governs; default the whole root.
2. **Tiers**: each tier's level, purpose, directories and default QM region;
   a single-level tier needs no QM region.
3. **Roles and parent order**: each role's path, kind, tier, QM region when it
   overrides the tier's default, and parent.
4. **Keeper gates**: the scientific condition each role's job must pass,
   beyond the baseline. A role with no project gate is marked "baseline only".
   For a `crest` role, offer its two project gates (below); never assume them.
5. **Archive**: its name and placement, and whether a better candidate may
   replace a provisional keeper or a role may hold parallel keepers. A name
   starting with `.` is refused.
6. **Naming**: the rule a canonical job's directory follows.

The defaults, confirmed in the same round:

- **Provenance**: rewrite the Label, keep the point.
- **Record**: a dated entry in `TREE.md`'s Record section. Ask whether it
  should also, or instead, go to a file of the person's own.

Write the answers to `TREE.md` only after the person agrees to the file being
written at the orcamon root.

## Reading the root

Inventory before planning, and never move on a guess:

```
orcamon ls                     # every job's status, flags and Label
orcamon ls --attention         # only the jobs that need a look, and why
orcamon show JOB               # one job's status, criteria and flags
orcamon notes JOB              # its Note and every Provenance line
orcamon files JOB              # what its directory holds
orcamon input JOB              # its level, layers, QM region and Hessian or coordinate source
```

A multilayer job's level and layers come from `input`: for example, a `method`
line of `QM/XTB B97-3c` with `total` and `medium` spin lines below it, and a
`regions` line naming `QMAtoms` and `ActiveAtoms`, with each set's size. The
level is reported in full; the QM region is the `QMAtoms` set, never
`ActiveAtoms`; `--json` names the atoms of each region.

For each role, find the candidate that passes its gate. The baseline gate is
always enforced: finished, with no attention flags. A project gate adds the
scientific condition the layout file records. Mark a role with no project gate
"baseline only" in the plan. A `crest` role's baseline gate is larger: its
whole ensemble is retained and its chosen conformer is recorded and seeds the
canonical geometry (see CREST roles and evidence).

- Exactly one passing candidate: promote it into the role's slot as a
  provisional keeper.
- Two or more passing candidates: stop that role and ask the person which they
  mean; the choice is scientific, not newest or lowest.
- No passing candidate: report the role empty and what the slot still needs.

## Keepers across passes

A pass promotes a passing candidate as a provisional keeper; passing gates
never make it final. When a provisional keeper's gate passes and its parent
role is final, you may offer to make it final at the end of the pass. Only the
person's yes does so; never offer final for a role whose parent is empty or
provisional.

A role can be final only while its parent role is final. When a parent role's
keeper changes, mark every keeper seeded from the old one **stale** in the role
map: keep its status, add the flag, and say which parent changed. A stale
keeper cannot be made final. It stops being stale when it is re-derived from
the new parent, or when the person says the old seed stands; record that
answer.

Two replacements follow the same move and rewrite rules as any other job:

- **A provisional keeper.** When the layout allows replacement, a better
  passing candidate replaces it. Send the old keeper to the archive like any
  other move and rewrite every Provenance line that names it, so a job moved
  twice is followed both times.
- **A final keeper.** Replace it only on the person's explicit say-so. Archive
  the old keeper and rewrite every Provenance line that names it, as for any
  move. The replacement is provisional even when its gate passes: the person
  has settled the old result, not the new one.

## The move plan

Write the plan before anything moves, and move nothing until the person says
yes to that exact plan. Name, for every job:

- every source and destination;
- each role's effective QM region: its own, else its tier's;
- whether the files are tracked (when the root is a git work tree,
  `git ls-files PATH` answers it);
- every relative reference to repair, by file and line;
- every Provenance line to rewrite: the file, the old Label and the new Label;
- every job held for live work, as "held: in use by LABEL";
- every job you cannot classify, as "unclassified, left in place", and ask
  about it.

## What a pass moves

Send to the exploration archive, when they are inside the scope and ended:

- failed or crashed jobs;
- frequency checks whose verdict is already recorded;
- superseded attempts and old keepers;
- an earlier TS round, archived with `_round1` in every name while the round
  that produced the keeper and each keeper's parent stay outside the archive;
- finished scratch scans.

A scan or check that is the parent of a keeper is lineage: archive it like the
rest, because its Label stays reachable through the rewritten Provenance
lines. A job you cannot classify stays where it is and is asked about.

The archive sits beside the tiers. The default is `_explore/`, and the
project's answer overrides it. Refuse a name starting with `.`: discovery skips
hidden directories, so archived jobs would vanish from `orcamon ls` and the
TUI. Archived jobs stay visible and keep their attention flags; read the
canonical layout alone with the archive excluded.

A pass never deletes, not even a throwaway frequency check. Deleting archived
jobs is a separate request naming the jobs; when disk space is the aim, offer
`orcamon clean JOB --scratch --dry-run` first.

## CREST roles and evidence

A role's kind may be `crest`. Its baseline gate is: finished with no attention
flags; the whole conformer ensemble retained; the chosen conformer recorded
with its index and its dE from the lowest (`orcamon energies DIR`); and that
conformer seeding the canonical geometry the role's parent order names. A job
seeded by a crest names that crest as its parent, not merely the directory
above it.

Two further conditions are project gates: offer them in the first pass's
questionnaire and record the answer, never assume either.

- the chosen conformer is the lowest;
- a frozen-core search carries its constraints file in the keeper, and the
  core is a declared atom set.

A chosen conformer that is not the lowest is reported -- in the plan, the role
map and the reaction's evidence table -- never silently accepted or refused.

A CREST keeper keeps its whole directory: the conformers, energies, best
structure, members, rotamer set, coordinate file, input and output. Keeping
only the best structure is not enough: check with `orcamon files JOB` that the
ensemble is still there, and read the chosen entry with `orcamon energies JOB`
and `orcamon geom JOB --point N`.

Each reaction's Record entry holds its evidence table:

| role | ensemble and size | chosen conformer | dE from the lowest | constraints | why it is evidence |
|---|---|---|---|---|---|
| `rc` (crest) | conformers 12 | 3 | +4.1 kJ/mol | none | conformer 3 seeds the canonical `rc` the `ts` search starts from |

## Live work stays

Leave in place every job `orcamon show` reports as running or queued, or cannot
decide about. Also leave in place every job whose files such a job's input
reads -- a seed geometry, a Hessian, a constraints file, a `%moinp`. Find
them before the plan is written: `orcamon input JOB` names the coordinate
file and Hessian an input reads; for a constraints file or a `%moinp`, read
the input itself.

List them in the plan as "held: in use by LABEL". They become candidates again
on a later pass, after the work they serve has ended.

## Provenance and references

A Provenance line is a leading `# orcamon` line -- `# orcamon draft:`,
`# orcamon new:` or `# orcamon replace:` in an ORCA input, `# orcamon crest
job:` in a job file. It
names a job by its Label, relative to the orcamon root, followed by a point:
`· cycle N`, `· structure N` or `· latest`. A draft carries every ancestor's
line, so each line names a different job.

Rewrite every Provenance line anywhere under the root that names a moved job:
that job's new Label, with its point kept. This covers keepers, archived jobs
and jobs left in place, and it applies on every pass, so a job moved twice is
followed both times. A draft's ancestors keep their own points; do not renumber
them.

Leave a Note's wording untouched. Fix a path in a Note only when it no longer
resolves. Repair relative references inside a moved job so its Hessian, seed
geometry, constraints file or `%moinp` still resolves. A canonical job must not
read from the archive: repair the reference, or re-derive the job. A Provenance
line naming an archived job is lineage, not a reference, and is allowed.

## Verifying the pass

After the moves, check every keeper and every job held for live work:

```
orcamon show JOB                    # finished, expected imaginary count, no flags
orcamon check JOB                   # no error for a missing coordinate file or Hessian
orcamon ls --exclude '_explore'     # the canonical layout alone; use your archive's name
```

`check`'s `output_exists` warning is expected on a finished job. Run
`orcamon check` on the job that reads a held job and confirm it is unchanged.
For a `crest` keeper, confirm with `orcamon files JOB` that the whole ensemble
is still there, and with `orcamon energies JOB` that the recorded chosen
conformer is the one that seeded the canonical geometry. No command sees a
reference that resolves into the archive, because the file still exists there,
so search the keepers' inputs for the archive's name and report every hit.

## The role map

End every pass with the role map: one row per role, giving its tier, kind,
effective QM region, status (empty, provisional or final), whether it is
stale, keeper Label and, for an empty or provisional slot, what it still
needs -- for example "no passing TS: two candidates have two imaginary modes"
or "parent RC not final". A role's effective QM region is its own, else its
tier's; a single-level role reports none. For a `crest` role the row also
names the chosen conformer's index and its dE from the lowest, and says when
it is not the lowest. For a provisional keeper whose gate passes and whose
parent is final, what it still needs is "awaiting the person's yes to final".
The role map is where the next work goes.

Write the same table to the pass's dated Record entry, with what was promoted,
what was archived, what became final and what was marked stale. Each
reaction's evidence table (CREST roles and evidence) belongs in that entry,
beside the role map.

## A worked answer

These names are one project's answer, not a rule. A project's own `TREE.md` is
the only source for its layout.

```
TREE.md (one project's answer)

Scope          .
Archive        _explore/ (beside the tiers)

Levels
  level      QM1       QM2   solvent
  method-a   method-a  -     -
  method-b   method-b  -     -

Tiers
  method-a/    level method-a, purpose: saddle and path
  method-b/    level method-b, purpose: endpoints and energy

Roles
  path  kind    tier         parent  gate                    status  keeper
  rc    opt     method-b/    -       baseline                empty   -
  ts    ts      method-a/    rc      one imaginary mode      empty   -
  irc   irc     method-a/    ts      converged at both ends  empty   -
  pc    opt     method-b/    ts      baseline                empty   -
  sp    energy  method-b/    rc      baseline                empty   -

Naming
  <tier>/<role>

Provenance
  rewrite the Label, keep the point

Record
  a dated entry in this file's Record section
```

That answer is single-level: QM2 is empty, and neither the tiers nor the roles
carry a QM region. A multilayer project fills them. One multilayer answer's
Levels, Tiers and Roles might read:

```
Levels
  level            QM1       QM2        solvent
  QM/XTB B97-3c    B97-3c    GFN2-xTB   -

Tiers
  method-c/        level QM/XTB B97-3c, purpose: saddles and path, default QM region {0:12}

Roles
  path  kind  tier        QM region  parent  gate                    status  keeper
  ts    ts    method-c/   -          -       one imaginary mode      empty   -
  irc   irc   method-c/   {0:24}     ts      converged at both ends  empty   -
```

Here the tier's directory is `method-c/` but its level is reported
`QM/XTB B97-3c`; `ts` uses the tier's default QM region `{0:12}`, `irc`
overrides it with `{0:24}`, and a pass reports each role's effective region.

On a first pass with an ended `ts` candidate that passes its gate and an `irc`
candidate that is not converged, the plan promotes the first `ts` into
`method-a/ts` as a provisional keeper, leaves the `irc` slot empty, and sends
the unconverged IRC and any failed attempts to `_explore/`. The role map then
says the `irc` slot is empty and needs a converged IRC whose parent is the
provisional `ts`; the `ts` cannot become final until its own parent, `rc`, is
final and the person says so. If the `rc` keeper is later replaced, the `ts`
keeper is marked stale until it is re-derived from the new `rc` or the person
says the old seed stands.

## A multilayer TS branch

A second worked answer, this time for the branch a multilevel TS hunt leaves
(`ts-multilevel.md`). The paths are the project's own; only the roles and
gates are fixed, and the labels below name the role, not a directory.

```
Roles
  role          kind        parent        gate
  rc            opt_freq    -             no imaginary mode outside ±50 cm-1
  ts_scan       scan        rc            a maximum inside the grid
  ts_optts_qm   optts       ts_scan       the saddle's mode, QM region free
  ts_opt_host   opt         ts_optts_qm   the host relaxed, QM region held
  ts_final      ts          ts_opt_host   the full system, one imaginary mode led by the TS-active atoms
  rc_sp         energy      rc            the single point at the chosen level
  ts_sp         energy      ts_final      the same, so RC and TS are comparable
  pc            opt_freq    ts_scan       the minimum from the product side of the scan, no imaginary mode outside ±50 cm-1
  pc_sp         energy      pc            the reverse barrier's endpoint
```

The PC branch is the descent route: `pc/1_opt_from_ts_scan` (an all-free
`Opt` from the first scan point past the ridge on the product side) ->
`pc/3_opt_freq` (an all-free `Opt Freq` under the RC's gate) ->
`pc/4_energy_dlpno` (the single point). There is no stage 2 by design: no
CREST search and no QM-only step. A product obtained by a host search around
the product guest is the archived host-relaxed variant, never the keeper: it
sits in a different host framework from the scan and the TS. The PC's parent
is the scan of the round that holds -- a second round's `_qm` scan, never the
archived `_round1` scan.

The all-free scan, the QM-only `OptTS` and the host-only `Opt` are one round;
the round that holds is the parent chain of `ts_final`, and the scan that
produced it stays outside the archive. An earlier round -- the one whose
saddle was lost -- is archived with `_round1` in every name, never deleted,
and so is every superseded candidate of a host relaxation (see
`host-relax.md`). Every keeper's parent job stays outside the archive, so the
chain is unbroken; a pass moves the earlier round, never a keeper's parent.

## What not to do

- Do not start a pass on your own, and do not repeat a declined suggestion.
- Do not run `orcamon clean` as part of a pass, and do not delete anything.
- Do not move a running or queued job, or a job whose files one reads.
- Do not promote a job because it is newest or lowest; only its gate promotes.
- Do not call a keeper final, or fill an empty role, on your own.
- Do not leave a Provenance line naming a Label that no longer exists.
- Do not ask a first pass's questions one at a time.
- Do not tidy a root of the form `HOST:PATH`.
- Do not treat a multilayer job as single-level: report its level in full and
  its effective QM region.
- Do not read `%qmmm ActiveAtoms` as the QM region; it names what may move.
- Do not keep only a CREST search's best structure, and do not assume its
  chosen conformer is the lowest.
