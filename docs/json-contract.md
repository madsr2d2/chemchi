# The JSON contract, exit codes and flags

Part of the chemchi manual; the front door is [README.md](../README.md).

## Status and attention flags

| status | meaning |
|---|---|
| `not run` | an input with no output |
| `queued` | the scheduler has it pending |
| `failed` | ORCA printed an error |
| `finished` | ORCA terminated normally; the flags say whether the result is good |
| `running` | alive, or output still fresh when liveness is unknown |
| `quiet` | liveness unknown and no output for `--quiet-after` seconds |
| `stopped` | gone without a termination line: killed, a time limit, a lost node |

Flag codes are part of the JSON contract: `failed`, `stopped`, `quiet`,
`opt_not_converged`, `scan_incomplete`, `irc_not_converged`,
`ts_hessian`, `ts_imaginary`, `minimum_imaginary`, `freq_missing`, `qm2_errors`,
`hessian_incomplete`, `docker_topology`, `crest_charge_mismatch`, `no_log`.
A docking job that kept no pose because DOCKER's topology check rejected every
optimisation raises `docker_topology`; `dock --no-topology-check` keeps such a
pose, for a pair that reacts as it docks.
A TOML CREST run whose log prints a molecular charge other than its first
level's raises `crest_charge_mismatch`, except a `protonate` or `deprotonate`
run, whose log prints the products' charge by design.
A finished job that asked for frequencies but produced no final frequency
block raises `freq_missing`: the negative-eigenvalue count it printed is the
optimizer's, not a frequency result.
A numerical frequency calculation that did not finish raises
`hessian_incomplete`: no frequencies were produced.
Imaginary modes are counted without a cutoff. Frequencies from a Hessian
computed mid-optimization are shown with their cycle and raise no
`ts_imaginary` or `minimum_imaginary` flag; a finished job left with only
such a block raises `freq_missing`.

An xtb or CREST run found without a log carries `no_log`: it has no
termination line to read, so its status comes from its process and the age
of its newest program file.

An IRC direction that stopped at MaxIter before reaching a minimum raises
`irc_not_converged`.

## Exit codes

| code | meaning |
|---|---|
| 0 | success; for `show` and `wait`, the job is not failed or stopped |
| 1 | the command worked, and the job (for `ls`: any listed job) is failed or stopped, or (`check`) the input has an error, or (`run`) ORCA exited at once |
| 2 | usage error, a job not found or ambiguous, or (view, focus) no TUI running |
| 4 | wait timed out, or focus was not taken by the TUI in time |
| 130 | interrupted |

## The JSON contract

Every command's `--json` prints one document, `{"schema": 1, ...}`, and
nothing else on stdout. That outer `schema` is the same for every
command, except a step's `pot status`: its document carries its own `schema`,
currently 10. Schema 2 added `candidates`, one row per Candidate; schema 3
reads every energy a step reports in kJ/mol, where schema 2 reported them
in kcal/mol; schema 4 names the route's `plan`, `scans`, `saddles`, `funnel`
and `reactions`, with each row's `rank`, `stage`, `scans`, `guesses`,
`saddles`, `ts` and `imaginary_modes`; schema 5 adds `notes`, the scans whose
held frame was no longer the pose's species and started from the pose; schema 6
adds `ranked`, the First-step saddles numbered `ts` from 1 by their stored
height (`scan`, `height_kj`, `barrier_kj`, `candidate`, `verified`, `job`, `ts`),
`[]` for a folder with no ranked saddle. Schema 7 dropped the screen's counts
and the top-level `stable`, `unstable`, `open_shell` and `screened`. Schema 8
reports the route as `Candidates → coordinates → grids → guesses under the
ceiling → OptTS → IRC saddles → verified`, with each grid's `name`, `computed`,
`not_computed`, `guess`, `above_ceiling` and `attempts` under `grids`.
Schema 9 renames the plan's and the funnel's `poses` to `aligned`, the number of
Aligned ECs the plan holds (0 for one molecule, whose starts are its
conformers), and adds the plan's `strained`. A Candidate row's `stage` reads
`same Drivers as c<N>` when the plan gridded c<N> for its Driver set instead of it
(ADR 0071). Schema 10 renames a Candidate row's `scans` to `grids` (the
grids that answer to it) and drops the top-level and the funnel's `scans`
(the plan's and the funnel's `grids` count the same grids). It adds
`unranked`, every saddle that takes no rank, in the array that names why:
`later_step`, `not_connected`, `unverified`, `h_atom_lost`, `no_change` and
`no_height`, always present, each row keyed as a `ranked` row; and `merged`,
each pass the merge folded into a kept saddle (`scan`, `into`, `job`,
`imaginary_modes`), so a merge hides no TS job and no mode. Every saddle,
ranked or not, carries `ts`, its provisional number from 0 in one order by
height above the step's reference (`ts` 0 is `ts-00`, the folder a `pot
prune` moves it to); a saddle with no such height (a Later step, a Not
connected saddle, a null height) comes after every one with a height, by its
IRC barrier, then its TS energy, then its grid name. Each row carries
`flags`, the quality codes of its saddle (`irc_not_converged`, `irc_short`,
`ts_relaxed`; `[]` for none), `height_kj`, its TS energy above the step's
reference, and `barrier_kj`, its intrinsic barrier: the TS energy above the
IRC end the partners are at. `pool` is named by partner label for one
molecule as for two, each its `source` and, for an `etkdg` or `supplied`
pool, `members` and `lowest_eh` (a supplied pool also `from`, `runtype` and
`verified`). `prune` is `{"state": "ready", "saddles", "frees_bytes"}` on a
finished step (the saddles a `pot prune` keeps as `ts-NN/` and the bytes it
deletes), `{"state": "pruned"}` on a pruned step, and null while the search
has work left. `pot prune --json` prints `tier` `prune`, `saddles` (each
`ts`, `grid` and `flags`), `renames` (old path to new, relative to the step)
and `freed_bytes`. `reactions` counts the distinct reactions the saddles
show, `planned_reactions` those that are a Candidate's own (a hit) and
`discovered_reactions` the rest; a step whose plan a replan dropped still
counts the saddles its grids hold, with `saddles` and `ts` beside them. The
species summary (`species.json` and `pot species --json`) carries its own
`schema`, currently 2: schema 2 numbers each edge's `ts` from 0, the same
number as `ranked`, where schema 1 numbered it from 1. A step writes no
view of itself: `pot status` is the only reader. The plan document, which `pot ts --plan-only
--json` prints with `tier` `plan`, carries `driver_sets`: `candidates`,
`gridded`, `same_drivers`, `images` and `every_candidate`.
`pot add --json` carries `outside`, the absolute paths of recorded ancestors
the provenance walk left out for lying outside the pot (`[]` when none), and
`added_jobs` and `total_jobs` for the state and supplied jobs it registers (a
step is found, never added). A pot holds one document, `pot.json`, schema 2,
with the sections `schema`, `name`, `conditions`, `target`, `jobs` (each
`path` and `kind`) and `prep_edges` (each `kind`, `parent`, `child`, `job`
and `note`), in that order. It lists no step: a step is any folder under the
pot, not inside another step or a hidden folder, that holds a `step.json`.
`pot init`, `pot conditions`, `pot add`, `pot status POT`, `pot route`, `pot
frontier`, `pot branch`, `pot target`, `pot check-prep` and `pot thermo` carry that schema, 2, where
schema 1 was the `pot.toml` manifest that listed its steps. `pot thermo --json`
carries `temperature_k`, `steps` (each `step`, `solvent`, `temperature_k`,
`molecularity`, `solvent_molarity`, `standard_state_label`, `standard_state_kj`,
`partners`, `reactions` with `ts`, `scan`, `job`, `candidate`, `rc_species`,
`pc_species`, `rc_smiles`, `pc_smiles`, `same_graph`, `molecularity`,
`solvent_molarity`, `standard_state_label`, `delta_e_kj`, `delta_g_corr_kj`,
`delta_g_1atm_kj`, `standard_state_kj`, `delta_g_1m_kj`, `imag_count`,
`ts_hash`, `partner_hashes`, `cached`, and `errors`), `skipped`, `computed` and
`cached`. `pot target --json`
carries `fragment_match` (`true` when the Target matched a fragment inside a
multi-fragment species complex, `false` when it matched the whole species)
and `regenerated` (`true` when the route's origin species already matched
the Target and the matched species has `match_count <= origin_count`, so
target-seeded 1-eq regeneration is excluded from `pot status`'s `reached` /
`best` headline while net stoichiometry gain `match_count > origin_count` counts
as reached). `pot branch --json` carries `species_id`, `source_geometry`,
`step`, `partner`, `draft` (`directory`, `input`, `geometry`, `atoms`,
`formula`, `charge`, `mult`), `stripped`, `edge` and `edge_added`. `pot frontier
--json` carries `kinetics_advisory` (`null`, or `{temperature_k,
best_barrier_kj, threshold_kj, half_life_days, message}` when the best minimax
barrier exceeds the 7-day Eyring threshold at `temperature_k`), `pairings`
(up to 5 untried stable-species × bulk-reagent pairs ranked by intermolecular
HOMO–LUMO gap and size-normalized local softness, each `{species_id,
species_formula, species_smiles, reagent, reagent_smiles, gap_ev, softness,
direction}`, or `[]` when xtb is unavailable), and on each `frontier[]` row
`probed_steps` (how many `--product` / `--mapped` steps start from the
species, which leave it `open`; 0 once an enumerating step, a step written
without `candidates.source.kind`, or a preparation edge has `branched` it),
`motifs` (specific functional-group/motif names), `new_motifs` (motifs newly
formed relative to the layer's start species, `[]` on start rows), and
`ring_closures` (intramolecular 5-/6-membered nucleophile–electrophile ring
closure pairs, each `{ring_size, nucleophile, nucleophile_element,
nucleophile_role, nucleophile_label, electrophile, electrophile_element,
electrophile_label, label}`), and `qm_sites` (`null` unless the row is open
or the start and xtb or the pot's `refs/vfukui/` cache answers for its
geometry; else GFN2-xTB `{electrophilic, nucleophilic, weak_bonds, label}`:
the top 3 heavy atoms by Fukui f(+) and f(-), each `{atom, element,
f_plus|f_minus, charge}` with 0-based `atom`, and the 3 weakest heavy-atom or
labile X–H bonds of Wiberg order at least 0.5, each `{atoms, elements,
order}`). `pot status
POT`'s `members` row `kind` is `step` for a step found under the pot, where
schema 1 said `explore`, or the registered job's kind. A step's `parent`
derives an `add_partner` or `drop_fragment` edge in `pot status`'s
`prep_edges` from the parent's species to the step's start; a state job named
as an edge's child without a point stands for each of its frames a step
starts from (`JOB:POINT`). 
A step holds one document, `step.json`, schema 1, with the sections
`schema`, `partners`, `candidates`, `consent`, `pools`, `plan`, `reference`,
`parent` and `pruned`, in that order (plus an optional `thermo` section written
by `pot thermo` and preserved across `pot prune`, holding `temperature_k`,
`solvent`, `entries` keyed by geometry hash and `reactions`). `pruned` is
null until `pot prune` finishes the step, then `renames` (each old
`grids/<name>/full` or `irc` to its `ts-NN/full` or `irc`; a pass the merge
folded into a kept saddle maps its `full` to that saddle's), `saddles` (each
kept saddle's `ts`, `grid` and quality `flags`, in number order) and `grids`
(every grid's record, keyed by name, with its saddle's paths renamed and
`files`: `attempts`, each attempt's end in `states`, `searched`,
`scan_input` and, for a kept saddle, `quality`, the flags its deleted files
gave). A path inside a pruned step that a provenance header or a JOB
argument names resolves through `renames`; `pot ts` and `pot propose`
refuse a pruned step with `pruned: a wider search is a new step folder`. `partners` is the labelled list, A then B, each
`label`, `job`, `smiles`, `elements`, `bonds` and `role` (`substrate`, or
`catalyst` for the partner a catalysed Candidate leaves unchanged).
`candidates` is `bounds`, `region`, `source`, `solvent`, `ceiling`, `starts`
and `ranked`, one row per Candidate (`rank`, `changes`, `products`).
`bounds` is `max_form`, `max_break` and `max_changes`, then `max_heavy_form`
when an omitted `--max-form` capped the formed bonds between two heavy atoms
(2 of the default 3).
`consent` is the Consent block (`supplied`, `defaults`, `unknown` and
`crest_ok`: which inputs were supplied, are known defaults or are unknown,
and which partners' conformer search is accepted). `pools` maps each
partner's label (`A`, `B`) to its pool record, whatever the pool's source:
`source` (`supplied`, `crest` or `etkdg`), `inputs`, `identity`, `frames`
(each `frame` number and its `energy_eh`), `lowest_eh`, `charge` and `mult`.
A supplied pool's `inputs` are `from` (the search, relative to the pool's
folder), `renumbered`, `identity` (`read` or `unreadable`),
`identity_reason`, `runtype`, `levels`, `quick`, `constraints` and
`crest_version`; a CREST pool's are `search`, the digest of the identity the
search was derived for; an ETKDG pool's are `atoms`, `elements`, `bonds`,
`charge`, `mult`, `solvent` and `count`. The record's `identity` is the
SHA-256 of its source, its inputs and its frames file. `parent` is null, or the step this one starts from
(`step`, relative to this step) and the species id of the geometry in it a
partner was taken from (`species`, in that step's charge and multiplicity). A derived section names the inputs it was built from: the
plan's `candidates` lists the set signature of every Candidate it was planned
from, and a `pot propose` that writes another set drops the plan, so the
next `pot ts` replans; each `reference` partner carries `identity`, its
pool record's identity (or, for a rigid partner of a pair, which holds no
pool, the digest of its own molecule). A pool whose identity, read from
its record and its frames file as they stand, is no longer the one a
`reference` partner names is not that reference's pool: every reader, `pot
status` among them, measures that partner again in memory from the pool's
lowest frame, and the next plan writes the reference again. Unchanged inputs keep both sections byte for byte.
`reference` is `level`, `solvent`, `partners` (`label`, `job`, `source`,
`identity`, `energy_eh`) and `energy_eh`. The plan section holds
`candidates`, `solvent`, `ceiling`, `starts`, `pool`, `poses`, `aligned`,
`grids`, `conformers` and `crest`. The plan's `pool` names each partner's
pool source by label (`{"A": {"source": "crest"}}`): `supplied`, `crest`,
`etkdg`, or `rigid` for a rigid partner of a pair, which holds no pool. A
two-partner plan's `poses` is empty and its `conformers` null: its starts are
`aligned`, one entry per Aligned EC (`name`, `answer`, `signature`, `conformers`
as `{"A": N, "B": M}`, `image`, `fit_cost`, `strained`, `forming`, `energy_eh`
and `pairs`). `name` carries the set's signature, the conformer pair and a hash of
the start's inputs; `answer` is the Candidate the start belongs to and
`signature` its set's; `fit_cost` is the fit's cost, `strained` is true when it is
above 2.0, `forming` lists each forming pair's `atoms`, `target` and relaxed
`distance`, and `pairs` the set's changes as atom pairs in the start's
numbering. A one-molecule plan holds `poses` (its Start pool, a row `point`,
`label`, `structure`, `energy_eh`, with `side` and `guest` kept) and no
starts. A grid
row is `name`, `start`, `answer`, `drivers`, `axes`, `atoms`, `changes`,
`consequences` and `set`, `start` naming the Aligned EC in `aligned` (or, for one
molecule, `p<N>` for pool member N) it scans from and `answer` its own Candidate, and each axis is `atoms`, `kind`, `begin`, `end`,
`points` and `driver`, and a Transferred hydrogen's axis (`kind`
`hydrogen`) also `donor`, as `atoms`, `begin` and `end`: the donor-H pair the
axis lengthens while it shortens the H-acceptor `atoms`, from the start's
donor-H distance to the start's H-acceptor distance. A grid record's axes
carry `donor` too. Each partner's conformer pool -- a supplied search's
`conformers.xyz`, a CREST search and its `crest_conformers.xyz`, or a rigid
molecule's ETKDG members `<N>/` and the `conformers.xyz` of those that kept
their bonds -- is the folder `pools/<label>/`, one source per folder, and each start's folder `starts/<name>/`
holds `start.json` (its
`schema`, `name`, `signature`, `input_hash`, `conformers`, `image`, `fit_cost`,
`strained`, `forming`, `energy_eh` and `pairs`), the fit's input and the held
relaxation. The docking folder's `pool.json` (written by `chemchi dock`) is
schema 2, its rows `point`, `a`, `b` and `structure`.
A grid folder, `grids/<name>/`, holds the grid's one record, `grid.json`
(schema 2), the outer scan, one `row-<N>` folder per row and the attempts'
`full/` and `irc/` jobs. The record names what the grid was built from --
`name`, `start`, `drivers` and `axes`, its identity: a record whose axes are
not the plan's grid's is another grid's work, and the grid runs again -- and
`reference`, the reference its heights and guess barriers were measured from
(`energy_eh` and each partner's pool `identity` by label): a record measured
from another reference is measured again from its stored energies, and
nothing reruns. It holds `answer` (the Candidate it answers to: `answer`,
`atoms`, `changes`, `set`), the scan's outcome once it ended (`e_stop`,
`rows`, `computed`, `not_computed`, `guess`, `guess_energy`,
`above_ceiling`, `guesses`, `failed`, `failure`), `attempt` (the attempt
standing in `full/`: its number and `guess`, the guess point it runs, as
`scan` -- `grid` or `long-donor` -- and `point`), `attempts` (each attempt
stepped aside under `attempt-<n>/`: `attempt`, `guess`, `folder`, `pass`,
`saddle`), `pass` (the gate pass: `scan`, `kind`, `answer`, `energy_eh`,
`imaginary`, `imaginary_modes`, `pairs`, `start`, `attempt` and, once the
merge folded it, `merged_into`) and `saddle` (`scan`, `kind`, `answer`,
`job`, `energy_eh`, `imaginary`, `imaginary_modes`, `height_kj`,
`verified`, `no_irc`, `reaction`, `ends`, `rc_energy_eh`, `pc_energy_eh`,
`barrier_kj`). An attempt is matched to its guess by that point, never by
its place in the guess list. A grid with a Transferred hydrogen that ended
with no Found saddle also holds `long-donor/` (its outer scan and rows), for
the scan with each donor end at the start's H-acceptor distance, its outcome
under the record's `long_donor`; its guesses run as the grid's attempts after
its own. `guesses` lists each guess the grid could make, as
`point`, `energy`, `barrier` and `above_ceiling`; `guess`, `guess_energy` and
`above_ceiling` describe guess 1, so a reader that knew only those three is
unchanged. `failed` is true and `failure` names why when the outer scan
or a row ended in xtb error or wrote no frame; such a grid gives no guess. A set file, which `pot
propose --resolve` writes for an encounter complex, carries its own `schema`,
currently 2: schema 2 removed the set's `reacting_pair` and stores energies
and the ceiling in kJ/mol, with a schema-1 file refused by every reader. A
step keeps no set file: `changes --against` and `derive --from-set` read a
Candidate from `step.json` (`--candidate N`), and `pot propose --mapped` and
`--product` write their one Candidate there. `pot propose --json`'s
`candidates` carries no `schema` of its own: the step document's versions
it. A planning `pot ts` (and `pot ts
--plan-only`) prints the Consent block as a `consent:` line and returns it
under `consent`. `describe --json`'s `sites[]` carries each site's `on` (the heavy atom an H
donor's hydrogen sits on, else `null`) and its sorted `region_atoms`, the
heavy atoms a Search region must mark for that site to react, and top-level
`ring_closures` lists intramolecular 5-/6-membered nucleophile–electrophile
ring-closure pairs (`[]` when none, `null` when bond orders cannot be perceived),
and top-level `qm_sites` holds a GFN2-xTB site summary shaped as on a frontier row, for
the geometry: computed with `--qm` (for the `--solvent` given, cached under
the chemchi cache folder), read from that cache alone without it, and `null`
when neither answers or the target is a CREST ensemble. `pot propose
--enumerate --atoms` with a region that admits no Candidate returns `widen`,
one `{"atom": "b0", "candidates": N}` row per heavy atom whose addition admits
a Candidate, and `[]` otherwise. `view --json` carries `as_region`, the string
`--atoms a0 a2` for the current selection inside a reaction folder's partner,
else `null`.

`pot ts` and a step's `pot status` refuse a folder an older version
wrote, before they write or start anything: a scan's `ts-active/` stage, a
`-nested-` scan folder or `nested.json`, a record a step kept before its one
document (`candidates.json`, `plan.json`, `reference.json`, a
`c<rank>/set.json` or a pool's `provenance.json`), or a `step.json` or
`pool.json` of another schema or one that is malformed or unreadable, is
named and the message ends `rerun in a fresh folder`. A folder holding no
`step.json` is refused the same way when it holds an older step record. A pot directory holding a
`pot.toml` or `campaign.toml` is refused by every `pot` action the same way,
and the pot-level queries refuse a step found under the pot in an older
format, or a folder under it holding only an older step record, naming it.
A Candidate row whose TS job runs also carries `imaginary_modes`,
every imaginary mode that job holds. Units are in
the key names (`_eh`, `_kj_mol`, `_s`); an
absent value is `null`. `show --json` carries the full report under
`"job"`, with these keys:

`schema`, `label`, `path`, `stem`, `run_types`, `method`, `basis`,
`charge`, `mult`, `layers`, `multilayer`, `n_atoms`, `n_qm_atoms`,
`nprocs`, `maxcore_mb`, `status`, `liveness_source`, `sched_id`, `cycle`,
`max_cycles`, `scan_step`, `scan_total`, `scan_coordinate`,
`wall_time_s`, `last_output_age_s`, `opt_converged`,
`opt_maxiter_reached`, `phase`, `criteria`, `negative_eigenvalues`,
`imaginary_freqs`, `freq_cycle`, `hessian_done`, `hessian_total`,
`hessian_incomplete`, `xtbexe_set`, `energy_eh`, `energy_label`,
`delta_kj_mol`, `scan_max_kj_mol`, `scan_max_at`, `qm2_errors`,
`crash_lines`, `attention` (a list of `{code, message}`), `program`,
`conformers`.

Beside `"job"`, `show --json` carries `"wavefunction"` for an ORCA job whose
input is unrestricted (`UHF`/`UKS`), not a singlet, or sets `STABPerform`,
when its output prints any of these facts: `stability` (`stable`, `restarted`,
`lowest_eigenvalue_eh`, `energy_change_kj`: what the restarts changed the SCF
energy by, `null` without a restart; the whole key `null` when no stability
analysis ran), `s2` (`expectation`, `ideal`, or `null`) and `spin`, a
`mulliken` and a `loewdin` list of the five largest `{atom, element, spin}`
by size. It is outside the report, so the report's schema is unchanged; a
job without these facts has no `wavefunction` key. `derive --json` carries
`resources` (`cores`, `maxcore_mb`, `stability`) under `draft` or `replace`
when `--cores`, `--maxcore` or `--stability` is given, and no such key
otherwise.

`ls --json` gives `{"schema", "root", "jobs": [...]}`, the same keys
without `crash_lines` and `criteria`. The report has its own `schema`,
currently 7, and changing the report's key set bumps it; schema 2 added
`program` (`"orca"`, `"xtb"` or `"crest"`) and `conformers` (a CREST run's
final unique conformer count, else `null`). schema 3 added
`hessian_done` and `hessian_total`: a numerical Hessian's
displaced-geometry gradients started and its total, both `null` when no
such Hessian is running. schema 4 added `hessian_incomplete`, true when
ORCA printed that the numerical frequency calculation is not complete.
schema 5 added `phase`, a running job's current stage (`"SCF"`,
`"Optimization"`, `"Hessian"`, `"IRC"` or `"DLPNO triples"`) read from the
last recognized banner in its output, else `null`. schema 6 added
`xtbexe_set`, true when a run's output carries ORCA's line that it set
`XTBEXE` for xtb, false when the output shows an xtb call without that
line, and `null` when neither can be read. schema 7 removed the `stalled?`
status value and the `stalled` flag code, with the key set unchanged.

`freqs --json` gives the job's frequencies as `n_modes`, `imaginary` and
`lowest_real`, and `freq_cycle`. When the only frequency block is one an
optimisation computed on its way, such as an OptTS's `Calc_Hess` Hessian
before it stopped at MaxIter, `freq_cycle` is that block's cycle and the
other three are `null`: the block is not the job's result, and `freqs --mode`
refuses it too. The text names it as the starting Hessian's (cycle 1) or the
Hessian's at cycle N. `freq_cycle` is `null` for a final block.

`freqs --mode --json` carries `mode.share`, a multilayer mode's host share:
`{"qm_region": q, "host": h}`, each region's part of the mode's total squared
displacement as a fraction rounded to four decimals. It is `null` when the
job is not multilayer (whose text output has no share line), when its QM atoms
are not known, or when the log printed the mode on the QM region only -- the
host's part is then unknown, not zero. The text line reads
`share  QM region 85 % · host 15 %` with the percentages rounded.

`ls --levels --json` gives `{"schema", "root", "levels": [...]}`, each level
with `method`, `jobs`, `newest_age_s` and `newest_job`.
