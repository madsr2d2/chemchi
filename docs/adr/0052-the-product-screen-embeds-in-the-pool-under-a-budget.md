# The product screen embeds in the pool, under a budget

## Status

Superseded in part by ADR 0064: the product screen is removed.

Accepted. Amends ADR 0020's product screen for how it schedules and bounds
its work; the chemistry the screen measures is unchanged.

## Context

`explore --screen` built every product species before it started any GFN2
job: `core/explore_screen.py::_screen` called `build/screen.py::species_forms`
in a serial loop over the distinct products, and only the xtb half ran in a
`ThreadPoolExecutor`. Each call expands a product's unassigned stereocentres
(up to `MAX_STEREO = 8` forms) and, per form, does `AddHs`, an ETKDGv3
`EmbedMultipleConfs` with three conformers and a fixed seed, and
`MMFFOptimizeMoleculeConfs` at 2000 iterations (UFF when MMFF has no
parameters, which is common for these products).

Measured on a 130-atom host–guest pair (326 distinct products, an
18-atom region):

- five products embedded in 9-11 s each;
- one product did not finish embedding in 240 s;
- two runs reached 47 and 54 minutes with zero products recorded and no xtb
  process started.

The cheapest scientific tier was the bottleneck deciding which chemistry a
person may explore, and it was silent while it was one: the screen printed
nothing until its end.

## Decision

- **One pool, one task per species key.** The screen runs one
  `ThreadPoolExecutor` with `cores(options)` workers for both halves of its
  work. A task embeds one distinct product key with `species_forms`, then
  optimises each of its forms at GFN2 in order; the partners' optimisations
  are submitted first. A separate embedding pool beside the xtb pool would
  run twice the cores while the two overlap, and a 2026-11-09 measurement
  found oversubscription costly: 24 processes with one thread each beat 12
  with two by 1.5x. One task per key also keeps the submission order the
  `wanted` insertion order, so the xtb calls and the recorded results do not
  depend on which species finishes first; the cost is that a key's stereo
  forms run one after another, which bounds the tail at `MAX_STEREO`
  optimisations and is accepted.

- **A species is whole, or unbuildable.** `species_forms` takes a wall-clock
  budget, `EMBED_BUDGET_S = 120` s per species across all its forms, enforced
  through ETKDG's `params.timeout` where the params object has it and checked
  before each form and each force-field step. It also checks it after each
  embedding, so a form that ran out is dropped with the whole species: a
  species that expires returns no forms. 120 s is about ten times the
  measured 9-11 s a product, and one product had gone past 240 s. A partial
  set of forms would let the lowest energy depend on where the clock stopped
  without saying so. A timed-out `EmbedMultipleConfs` returns `[-1]`, which is
  truthy, so a conformer id below zero counts as an embedding failure rather
  than a conformer. `SEED`, `CONFORMERS`, `RELAX_ITERS`, `MAX_STEREO` and the
  MMFF-then-UFF choice are unchanged; a force-field call already running is
  not interrupted, and `RELAX_ITERS` bounds it. A partner is exempt
  (`budget=None`): a partner that cannot be embedded aborts the screen, and
  base embeds a partner however long it takes.

- **The screen records no new key.** A species that ran out or that raised is
  recorded as a species with no forms is recorded today: `stable: false` and
  `product_energy_kj: null`. `REPORT_SCHEMA` and the `candidates.json` key set
  are unchanged. A timed-out species reads as unstable, and a rerun does not
  retry it.

- **Finished Candidates are checkpointed.** `candidates.json` is written as
  soon as a Candidate's product keys are all screened, every
  `max(1, len(pending) // SCREEN_WRITE_CHUNKS)` recordings and once at the end,
  through a temporary file in the same folder that is replaced over the
  target. A kill across hours of embedding therefore keeps the Candidates that
  finished, which a rerun skips, and a kill during the write leaves the
  previous checkpoint whole. There is no separate cache of embedded
  geometries: the checkpoint is the existing record.

- **A long screen reports progress.** On standard error, the screen prints
  `explore --screen: embedded N of M products` under a lock after every
  `max(1, M // SCREEN_WRITE_CHUNKS)` product keys whose `species_forms` has
  returned or raised, and at `N == M`, where M is the number of distinct
  product keys. Standard output and `--json` are unchanged, so a person can
  tell a slow screen from a hung one without the output it writes changing.

- **A stop ends the work in flight.** Ctrl-C, or a partner that cannot be
  optimised, ends the GFN2 optimisation already running as well as cancelling
  the queued species, then the interrupt writes the checkpoint and re-raises.
  Without that, the command waits out an optimisation with minutes left on it,
  because the pool's threads are joined at exit. The wait between finished
  species is bounded (`SCREEN_POLL_S`, half a second): an unbounded wait does
  not see Ctrl-C until a species ends, which on this screen may be the whole
  embedding budget away. A species still embedding is not ended: RDKit offers
  no way to cancel it from outside, and the pool joins its threads at exit, so
  the command exits once that embedding finishes or reaches its budget, at
  most `EMBED_BUDGET_S` later. The checkpoint is already written by then.

- **The screen keeps the person's SIGINT handler.** RDKit's embedding
  installs its own SIGINT handler and leaves it in place (measured on RDKit
  2026.03.6: after one `EmbedMultipleConfs`, even in the main thread, a SIGINT
  no longer raises `KeyboardInterrupt`). While its handler is active, a Ctrl-C
  cancels the embedding in flight, which raises `KeyboardInterrupt` in that
  worker and reaches the screen's stop through the species' future. Once the
  species are embedded, though, the leaked handler swallows the signal. Base
  behaved the same way: a Ctrl-C killed the xtb processes in the terminal's
  group and the screen recorded those species as unstable. The screen saves
  the handler it started with, puts it back after the partners are embedded
  (however that ends) and before each wait, for the partners and between
  species, and restores it when the screen ends.

Rejected: a second pool for embedding (oversubscription, above); a per-form
budget (a species with eight forms would cost eight times one product's
budget); retrying a species that timed out on a rerun (its record would have
to say why it is unstable, which is a new key); and interrupting a force-field
call (RDKit offers no way in; the iteration cap bounds it).

The guards are `test_the_embed_budget_bounds_a_slow_species`,
`test_a_timed_out_embedding_is_a_failure`,
`test_the_budget_expiring_in_the_last_form_drops_the_species`,
`test_a_typical_species_is_unchanged_by_the_budget`,
`test_the_threaded_embedding_is_deterministic`,
`test_the_screen_pools_the_embedding_and_matches_the_serial_result`,
`test_a_candidate_with_no_products_is_screened_at_once`,
`test_a_species_that_raises_fails_only_its_key`,
`test_a_partner_failure_records_no_candidate`,
`test_an_interrupt_keeps_the_recorded_candidates`,
`test_a_real_interrupt_reaches_the_screen_after_rdkit_has_embedded`,
`test_a_real_interrupt_reaches_the_screen_while_a_partner_optimises`,
`test_the_screen_reports_embedding_progress`,
`test_the_screen_checkpoint_survives_a_kill` and
`test_the_candidates_checkpoint_survives_a_mid_write_failure`.
