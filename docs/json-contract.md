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
`not_computed`, `guess`, `above_ceiling` and `attempts` under `grids`; the
`scans` row key still names the grid folders under `scans/`. Schema 9 renames the plan's and the funnel's `poses` to `aligned`, the number of
Aligned ECs the plan holds (0 for one molecule, whose starts are its
conformers), and adds the plan's `strained`. A Candidate row's `stage` reads
`same Drivers as c<N>` when the plan gridded c<N> for its Driver set instead of it
(ADR 0071). Schema 10 adds `unranked`, every saddle that takes no `ts`
number, in the array that names why: `later_step`, `not_connected`,
`unverified`, `h_atom_lost`, `no_change` and `no_height`, always present, each
row keyed as a `ranked` row without `ts`; and `merged`, each pass the merge
folded into a kept saddle (`scan`, `into`, `job`, `imaginary_modes`), so a
merge hides no TS job and no mode. A step writes no view of itself: `pot
status` is the only reader. The plan document, which `pot ts --plan-only
--json` prints with `tier` `plan`, carries `driver_sets`: `candidates`,
`gridded`, `same_drivers`, `images` and `every_candidate`.
`pot add --json` carries `outside`, the absolute paths of recorded ancestors
the provenance walk left out for lying outside the pot (`[]` when none). A
supplied pool's `pool/provenance.json` stores its `source` relative to that
folder; a record written before, with an absolute `source`, is still read.
`plan.json` is schema 8, with
`schema`, `solvent`, `ceiling`, `starts`, `pool`, `poses`, `aligned`, `grids`,
`conformers` and `crest`. A two-partner plan's `pool` names each partner's own
pool, and its `poses` is empty and its `conformers` null: its starts are
`aligned`, one entry per Aligned EC (`name`, `answer`, `signature`, `conformers`
as `{"A": N, "B": M}`, `image`, `fit_cost`, `strained`, `forming`, `energy_eh`
and `pairs`). `name` carries the set's signature, the conformer pair and a hash of
the start's inputs; `answer` is the Candidate the start belongs to and
`signature` its set's; `fit_cost` is the fit's cost, `strained` is true when it is
above 2.0, `forming` lists each forming pair's `atoms`, `target` and relaxed
`distance`, and `pairs` the set's changes as atom pairs in the start's
numbering. A one-molecule plan holds `poses` (its Start pool, a row `point`,
`label`, `structure`, `energy_eh`, with `side` and `guest` kept) and no
starts. Schema 7 replaces `scans` and `nested_bound` with `grids`: a grid
row is `name`, `start`, `answer`, `drivers`, `axes`, `atoms`, `changes`,
`consequences` and `set`, `start` naming the Aligned EC in `aligned` (or, for one
molecule, `p<N>` for pool member N) it scans from and `answer` its own Candidate, and each axis is `atoms`, `kind`, `begin`, `end`,
`points` and `driver`. Schema 8 adds `donor` to a Transferred hydrogen's axis
(`kind` `hydrogen`), as `atoms`, `begin` and `end`: the donor-H pair the axis
lengthens while it shortens the H-acceptor `atoms`, from the start's donor-H
distance to the start's H-acceptor distance, and replaces a grid's `pose` and
the two-partner `poses` rows with `start` and `aligned`. `grid.json`'s axes carry
`donor` too. Each start's folder `aligned/<name>/` holds `start.json` (its
`schema`, `name`, `signature`, `input_hash`, `conformers`, `image`, `fit_cost`,
`strained`, `forming`, `energy_eh` and `pairs`), the fit's input and the held
relaxation. The docking folder's `pool.json` (written by `chemchi dock`) is
schema 2, its rows `point`, `a`, `b` and `structure`.
A grid folder holds `grid.json` (its schema, `name`, `start`, `drivers`,
`axes`, `e_stop`, `rows`, `computed`, `not_computed`, `guess`, `guess_energy`,
`above_ceiling`, `guesses`, `failed` and `failure`), the outer scan, and one
`row-<N>` folder per row. A grid with a Transferred hydrogen that ended with no
Found saddle also holds `long-donor/`, laid out the same (its own
`grid.json`, outer scan and rows), for the scan with each donor end at the
start's H-acceptor distance; its guesses run as the grid's attempts after its
own. `guesses` lists each guess the grid could make, as
`point`, `energy`, `barrier` and `above_ceiling`; `guess`, `guess_energy` and
`above_ceiling` describe guess 1, so a reader that knew only those three is
unchanged. `failed` is true and `failure` names why when the outer scan
or a row ended in xtb error or wrote no frame; such a grid gives no guess. An old
folder's `nested.json` is schema 1: `schema` and `attempts`, an attempt
holding the old scan's keys plus `held`, `scanned` and `held_separation`, and
its `folder` once planned. `set.json` carries its own
`schema`, currently 2: schema 2 removed the set's `reacting_pair` and stores
energies and the ceiling in kJ/mol, with a schema-1 file refused by every
reader. `candidates.json` carries its own `schema`, currently 5: schema 2 added
the Candidates' `starts`; schema 3 added `consent` (`supplied`, `defaults`,
`unknown` and `crest_ok`: which inputs were supplied, are known defaults or are
unknown, and which partners' conformer search is accepted); schema 4 dropped
the product screen's record (top-level `open_shell`, each partner's
`energy_kj`, and each Candidate's `screen`); schema 5 dropped `poses` and
`conformers` from the consent lists, since an exploration no longer docks; and
schemas 2 to 5 are still read, with a schema-3 file's screen keys and an older
file's two consent names ignored. A planning `pot ts` (and `pot ts --plan-only`) prints it as a `consent:`
line and return it under `consent`, which is `null` for the invocation that
read a schema-2 file. `describe --json`'s `sites[]` carries each site's `on` (the heavy atom an H
donor's hydrogen sits on, else `null`) and its sorted `region_atoms`, the
heavy atoms a Search region must mark for that site to react. `pot propose
--enumerate --atoms` with a region that admits no Candidate returns `widen`,
one `{"atom": "b0", "candidates": N}` row per heavy atom whose addition admits
a Candidate, and `[]` otherwise. `view --json` carries `as_region`, the string
`--atoms a0 a2` for the current selection inside a reaction folder's partner,
else `null`.

`pot ts` and a step's `pot status` refuse a folder an older version
planned, before they write or start anything: a `pool.json` or `plan.json`
of another schema or one that is malformed or unreadable, is named and the
message ends `rerun the plan in a fresh folder`. A `plan.json` of an older schema is the one
exception for `pot ts`, which replans it, as it plans a folder that holds no
plan or when a planning flag is given.
`pot status` reads no older plan: it exits 2 naming the plan's schema and ends
`rerun the plan in a fresh folder`. A Candidate row whose TS job runs also carries `imaginary_modes`,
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
