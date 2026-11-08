# A reaction barrier from a transition state

## Contents

- The workflow
- Gate the transition state
- Choose the path
- Build the endpoints
- On a multilayer host
- The single-point level
- Consent, run and gate
- Report
- Where it lands

## The workflow

Turn a finished transition state (TS) job into a reaction barrier: the two
endpoint complexes it connects, a single point on each at a higher level, and
the forward and reverse barriers with their free energies and rates. Every
question here is the person's -- run the IRC first, how many steps, which
level, which endpoint is which -- so ask each one through the ask-user widget,
with options and your recommendation. Nothing is run
until the person consents.

## Gate the transition state

Confirm the TS job is finished, has exactly one imaginary mode, and has a
`<stem>.hess`. `orcamon show` gives the status, `orcamon freqs` the imaginary
modes, and `orcamon files` the Hessian. A job that is not a finished,
single-imaginary-mode saddle with a Hessian is not a barrier's starting point:
stop and say which of the three it fails. A barrier quoted from a Scan
endpoint is not IRC-confirmed: say so, unless an IRC from the transition state
reaches the same minimum.

## Choose the path

Ask two things:

- **Run the IRC first?** Yes is a real IRC that shows the TS really connects
  the two minima; No is a quicker setup that moves off the saddle in one large
  step each way. The one-step IRC is a device to get the endpoints, not a
  result.
- **How many steps each direction?** One for the quick path, about 20 for the
  IRC-first path. The step size of the quick path defaults to a large initial
  displacement and can be raised.

Write the path with `orcamon derive JOB --irc --draft irc` into an `irc/` child of
the TS folder, with `--keywords` naming IRC at the TS's own level; the step
count (`--irc-steps`) and the initial displacement (`--irc-step-size`) come
from the answers. Start it only when the person says so, then `orcamon wait`.

When `explore.md` hands a TS over, this section is already answered: a TS
from an `explore.md` Seed set already has its `irc/`, `RC/` and `PC/`. When
the person later asks for its barrier at a higher level, the path and the
step count are already answered, and only the single-point level is asked.
The table's height is E(TS) − E(separated partners), on one scale across the
exploration, and its IRC-local `E(TS)-E(RC)` stands beside it; this workflow
reports its own forward and reverse barriers from the endpoints it builds.

## Build the endpoints

From the path's two endpoint geometries, write an `opt freq` job for each with
`orcamon derive JOB --point N --draft RC --inhess TS` (and `--draft PC` for the
other), at the TS's own level (`--keywords` naming `Opt Freq` where the TS
named `OptTS Freq`), seeded from the TS Hessian by `--inhess`. Do this before
the temporary IRC is deleted. Put them in `RC/` and `PC/`
under the TS folder, uppercase. Report what each endpoint is -- its
`orcamon notes`, its `orcamon connectivity`, and how far it moved from the TS
by `orcamon compare` -- and let the person say which is the reactant (RC) and
which the product (PC): their answer names them, whatever the IRC's sign.

On the quick path, once the barrier is quoted, the temporary one-step IRC
directory is deleted (ADR-0007), so the tree is the TS with its two endpoints.
The full IRC of the IRC-first path is a result and is kept.

## On a multilayer host

On a multilayer system the endpoints come from `ts-multilevel.md`'s chain,
not from an IRC written for this step: the RC is the minimum that seeded the
scan, and the PC is the minimum from the product side of the scan, built by
descent from the first point past the ridge. When there is no PC, report the
forward barrier and say there is no reverse barrier. The IRC is offered here,
not required, and a barrier without one is labelled "not IRC-confirmed". Each
single point keeps the job's own layers and solvent and upgrades only the QM
region's method, so RC and TS stay comparable.

## The single-point level

Ask for the single-point level **including solvent**, proposing the likeliest
from the TS job's own method and solvent and the folder's levels
(`orcamon ls --levels`). Write `orcamon derive JOB --single-point --draft sp`
at that level, into `sp/` in the TS folder and into `RC/sp/` and `PC/sp/`: it keeps the
multilayer layer, the charge and the multiplicity, and drops the run-type
blocks so the input is a clean single point.

## Consent, run and gate

List every job the workflow will write and run -- the path, the two
optimisations, the three single points -- with a cost estimate, and name the
temporary directory it will delete. Ask once; a yes covers that whole list, and
a change to it re-asks. Run each with `orcamon run` and follow it with
`orcamon wait`.

After each optimisation, gate the endpoint: it must be a minimum (`orcamon
freqs`, no imaginary mode) and its `orcamon connectivity` must show the bond
the reaction forms or breaks. If it is not a minimum, its connectivity is not
the expected change, or it optimised back onto the TS or into another basin
(`orcamon compare`), stop and offer the full IRC rather than quoting a barrier
from it.

## Report

With all six jobs finished, `orcamon barrier` takes the three single-point
jobs as `TS RC PC` and the three geometry-tier jobs on `--ts-freq`,
`--rc-freq` and `--pc-freq`: it gives the electronic barrier, and with the
frequency jobs the free-energy barrier, `dH`, `T*dS`, the 1 atm→1 M
standard-state term (zero: RC, TS and PC are one species each), the Wigner
coefficient and both rate constants. Give forward as `E(TS)-E(RC)` and
reverse as `E(TS)-E(PC)`, at the temperature the jobs computed -- ask which when a job computed several.
The composite free energy, and why it is the geometry tier's free energy plus
the single-point change rather than the geometry method's own energy, are in
ADR-0006.

## Where it lands

```
ts/
  job.*  sp/  RC/{job.*, sp/}  PC/{job.*, sp/}
```

The TS folder keeps its own data; each endpoint is a child with its own single
point, and the TS's single point sits beside them. On the quick path no `irc/`
remains; on the IRC-first path it holds the kept path.
