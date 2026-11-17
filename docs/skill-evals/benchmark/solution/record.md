# The benchmark record

- date: 2026-10-30
- chemchi revision: 1d6c1da
- reaction.md revision: 7c8caf9
- the set's commit: unknown
- ORCA: 6.1.1
- xtb: 6.7.1
- CREST: 3.0.2
- driver and model: the procedure arm (no model)
- cores: 8
- wall-clock limit per run: 12.0
- solvent: ALPB(water)
- line: a development line: the set's results were looked at before this run, so it is not a held-out measurement

## The procedure arm

the set route: the mapped reaction (`propose --mapped`)

| funnel | count |
| --- | --- |
| in scope | 18 |
| built | 15 |
| a stable Target complex | 8 |
| a passing TS | 7 |
| the reference's products | 7 |
| hit | 6 |
| the level's answer | 13 |

`the level's answer` counts the entries whose run ended in what the level says about the planned reaction: `hit`, `barrierless, product reached` or `no stable product`. A reaction that has no barrier, or no stable product, at this level is answered, not missed, even where the reference gives a barrier; every other stage is a chain failure. `no barrier` is not counted: the chain does not confirm the product there.

### Stages

| stage | entries |
| --- | --- |
| out of scope | 0 |
| not run | 0 |
| built failed | 0 |
| no stable product | 1 |
| no barrier | 0 |
| barrierless, product reached | 6 |
| gate failed | 0 |
| endpoints failed | 0 |
| another reaction | 4 |
| hit | 6 |
| limit | 0 |
| job failed | 1 |

No entry is out of scope.


## The procedure arm, given the product

the given-product route: `propose --product` with the unmapped reference product, option 1

| funnel | count |
| --- | --- |
| in scope | 18 |
| built | 0 |
| a stable Target complex | 0 |
| a passing TS | 0 |
| the reference's products | 0 |
| hit | 0 |
| the level's answer | 0 |

### Stages, given the product

| stage | entries |
| --- | --- |
| out of scope | 0 |
| not run | 18 |
| built failed | 0 |
| no stable product | 0 |
| no barrier | 0 |
| barrierless, product reached | 0 |
| gate failed | 0 |
| endpoints failed | 0 |
| another reaction | 0 |
| hit | 0 |
| limit | 0 |
| job failed | 0 |

## The agent arm

| funnel | count |
| --- | --- |
| reactant pairs | 18 |
| built | 0 |
| a planned reference reaction | 0 |
| a passing TS | 0 |
| hit | 0 |

### Stages, per reactant pair

| stage | reactant pairs |
| --- | --- |
| out of scope | 0 |
| not run | 18 |
| built failed | 0 |
| no stable product | 0 |
| no barrier | 0 |
| barrierless, product reached | 0 |
| gate failed | 0 |
| endpoints failed | 0 |
| another reaction | 0 |
| hit | 0 |
| limit | 0 |
| job failed | 0 |

### The planned sets

none: the agent arm was not run.

## By reactant pair

| reactant pair | entries | runs | hits |
| --- | --- | --- | --- |
| C=O.[OH-] | 1 | 1 | 0 |
| CC=O.[OH-] | 1 | 1 | 1 |
| CC(C)=O.[OH-] | 1 | 1 | 0 |
| C=O.[O-]O | 1 | 1 | 0 |
| CC=O.[O-]O | 1 | 1 | 0 |
| CC(C)=O.[O-]O | 1 | 1 | 0 |
| CCl.[OH-] | 1 | 1 | 1 |
| CBr.[OH-] | 1 | 1 | 1 |
| CCl.[C-]#N | 1 | 1 | 0 |
| CCl.[SH-] | 1 | 1 | 1 |
| COC(C)=O.[OH-] | 1 | 1 | 0 |
| COC=O.[OH-] | 1 | 1 | 0 |
| C1CO1.[OH-] | 1 | 1 | 1 |
| C1CO1.[SH-] | 1 | 1 | 1 |
| C=CC=O.C[S-] | 1 | 1 | 0 |
| C=CC(C)=O.[C-]#N | 1 | 1 | 0 |
| C=O.N | 1 | 1 | 0 |
| CC=O.CN | 1 | 1 | 0 |

## By bond-change signature

| bond changes | entries | hits |
| --- | --- | --- |
| 1 formed between the partners, 0 formed within them, 0 broken between, 0 broken within; hydrogen does not move | 12 | 1 |
| 1 formed between the partners, 0 formed within them, 0 broken between, 1 broken within; hydrogen does not move | 6 | 5 |

## Per run

| reactant pair | run | given | reacting pair | wall time | verdict | hit |
| --- | --- | --- | --- | --- | --- | --- |
| C=O.[OH-] | S1 | set |  | 66.1 s | barrierless, product reached | none |
| CC=O.[OH-] | S2 | set | 0 3 | 132.7 s | hit | S2 at ec-1/ts |
| CC(C)=O.[OH-] | S3 | set | 0 3 | 36.7 s | barrierless, product reached | none |
| C=O.[O-]O | S4 | set |  | 324.9 s | another reaction | none |
| CC=O.[O-]O | S5 | set |  | 234.7 s | another reaction | none |
| CC(C)=O.[O-]O | S6 | set |  | 234.9 s | another reaction | none |
| CCl.[OH-] | S7 | set | 0 2 | 203.1 s | hit | S7 at ec-1/push/ts |
| CBr.[OH-] | S8 | set | 0 2 | 208.1 s | hit | S8 at ec-1/push/ts |
| CCl.[C-]#N | S9 | set | 0 2 | 222.9 s | another reaction | none |
| CCl.[SH-] | S10 | set | 0 2 | 152.4 s | hit | S10 at ec-1/ts |
| COC(C)=O.[OH-] | S11 | set | 0 4 | 67.4 s | barrierless, product reached | none |
| COC=O.[OH-] | S12 | set |  | 64.4 s | job failed | none |
| C1CO1.[OH-] | S13 | set | 0 2 | 170.5 s | hit | S13 at ec-1/ts |
| C1CO1.[SH-] | S14 | set | 0 2 | 143.0 s | hit | S14 at ec-1/ts |
| C=CC=O.C[S-] | S15 | set |  | 234.9 s | barrierless, product reached | none |
| C=CC(C)=O.[C-]#N | S16 | set |  | 144.6 s | barrierless, product reached | none |
| C=O.N | S17 | set | 0 4 | 120.2 s | barrierless, product reached | none |
| CC=O.CN | S18 | set | 1 8 | 136.9 s | no stable product | none |

## The agent arm's questions

none: the agent arm was not run.

## Another reaction

| entry | reactant pair | sibling | same products | TS | formed | broken |
| --- | --- | --- | --- | --- | --- | --- |
| S4 | C=O.[O-]O | none | no | ec-1/opt | O-C, O-H | O-O, C-H |
| S5 | CC=O.[O-]O | none | no | ec-1/opt | O-C, O-H | O-O, C-H |
| S6 | CC(C)=O.[O-]O | none | no | ec-1/opt | O-C, O-H | O-O, C-H |
| S9 | CCl.[C-]#N | none | yes | ec-1/ts | none | none |

## The gap between the arms

the agent arm was not run, so there is no gap to show

## Earlier records

| row | this record | b6d0332 |
| --- | --- | --- |
| in scope | 18 | 18 |
| built | 15 | 18 |
| a stable Target complex | 8 | 8 |
| a passing TS | 7 | 7 |
| the reference's products | 7 | 7 |
| hit | 6 | 6 |
| the level's answer | 13 | — |
| out of scope | 0 | 0 |
| not run | 0 | 0 |
| built failed | 0 | 0 |
| no stable product | 1 | 1 |
| no barrier | 0 | 0 |
| barrierless, product reached | 6 | 6 |
| gate failed | 0 | 0 |
| endpoints failed | 0 | 0 |
| another reaction | 4 | 1 |
| limit | 0 | 0 |
| job failed | 1 | 4 |

## Terms

The procedure arm is given each entry's Bond-change set (`propose --mapped`), and the agent arm neither that nor the product. This set is chemchi's own solution-phase data, run under ALPB(water) and scored by bond changes alone: no reference energies and no TS-tools figure.

The record holds outcomes, stages, counts, bond-change signatures and wall times only: no energy, geometry, frequency or ORCA output text.
