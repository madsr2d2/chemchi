# Relaxing the host around a minimum or a transition state

`host-relax` puts a multilayer system's host at a minimum around a held QM
region. Around a transition state it relaxes the host only, so the saddle is
kept and the barrier includes the host reorganisation. It is callable on its
own, for a minimum or a TS, and `ts-multilevel.md` calls it under host policy
(c).

## Contents

- The contract
- The CREST job
- Discard what moved
- Rank at GFN2, then at the project level
- Optimise the keepers
- What stays and where
- The naming

## The contract

The input is a **job at the project level** whose QM region is to be held. An
xtb geometry is refused: CREST would hold it at the wrong level, so its
constrained optimisation would describe a different system. Say that and ask
for the project-level job instead.

The output is one host-relaxed job in the tree, with every other candidate
archived, and the number the person asked for: the relaxed host geometry, or
the TS barrier computed on it.

## The CREST job

Write one bounded CREST `imtd-gc` job (Mode 1) with GFN-FF dynamics, the
ensemble optimised at GFN2, and the QM region held:

`orcamon derive SRC --crest imtd-gc --method gfn2 --md-method gfnff --hold HOLD --quick-mode mquick --draft DIR`

`mquick` is the recommended bound: one metadynamics iteration, which fits the
half-hour this step is meant to take. The person may choose `quick` or
`squick` instead; ask, with `mquick` first. The held set is the job's QM
region, not the TS-active atoms, and it is written as the person's group or
the input's `%qmmm QMAtoms`. Run the job with `orcamon run`, and follow it
with `orcamon wait`.

## Discard what moved

A held coordinate that moved means the conformer is a different species, not
the one whose host is being relaxed. Check every conformer's held coordinate
with `orcamon measure JOB I J --point N` and discard the conformers whose coordinate
moved more than 0.1 Å from the input's; say how many were dropped and which.
A dropped conformer is archived, never promoted, however low its energy.

## Rank at GFN2, then at the project level

Take the 10 lowest conformers at GFN2 with `orcamon energies` -- never from
`ensemble_energies.log`, which is written in completion order and cannot be
paired with the ensemble. A GFN ranking does not survive a change of level, so
these 10 are candidates, not keepers. Write a project-level single point for
each, at the SRC job's own level: its method line, its layers and its solvent.

## Optimise the keepers

Take the 3 lowest at the project level and write a project-level `Opt` for
each:

- around a **TS**, the host free only: `%qmmm ActiveAtoms` is the host, so the
  QM region and its boundary shell are held and the saddle survives.
- around a **minimum**, all atoms free.

The lowest wins, once its held coordinate is checked again: within 0.1 Å
of the input's.

- Around a **minimum**, only the winner gets a `Freq`; gate it at no
  imaginary mode outside ±50 cm⁻¹.
- Around a **TS**, the winner's host-only `Opt` has no frequencies, and the
  input's `OptTS Freq` belongs to the host before relaxation. Hand the winner
  back to `ts-multilevel.md` as its step 3: a full `OptTS Freq` from the
  winner, all atoms free, with the step-3 seed check. Its gates -- one
  imaginary mode led by the TS-active atoms -- and the host share from
  `orcamon freqs --mode` are read from that job, never from the `Opt`.

Report the barrier on the relaxed host; under host policy (c) report both
barriers and the host RMSD between the two TS hosts.

## What stays and where

The winner stays in the tree, in the TS's or the minimum's own `ts/` or
`rc/` folder. The other candidates, their single points and every dropped
conformer go to the exploration archive beside the tiers; nothing is deleted.
Every job's Note says what it is for, so the chain survives the archive.

## The naming

With host-relax on a minimum:

```
1_opt
2_crest_host
2_opt_c<N>
3_opt_freq
4_energy_<method>
```

Around a TS the same numbers name the host-relaxed candidates and the winning
`Opt`; the TS's own `OptTS Freq` keeps its number from the naming rule in
`ts-multilevel.md`.
