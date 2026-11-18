# The benchmark record

- date: 2026-10-30
- chemchi revision: 762855b
- reaction.md revision: 6acea08
- the set's commit: unknown
- ORCA: 6.1.1
- xtb: 6.7.1
- CREST: 3.0.2
- driver and model: the procedure arm (no model), the NEB-TS guessed from the push's peak
- cores: 8
- wall-clock limit per run: 12.0
- solvent: ALPB(water)

## The procedure arm

the set route: the mapped reaction (`propose --mapped`)

| funnel | count |
| --- | --- |
| in scope | 18 |
| built | 18 |
| a stable Target complex | 8 |
| a passing TS | 8 |
| the reference's products | 7 |
| hit | 6 |

### Stages

`barrierless, product reached` is a correct verdict where the entry is barrierless, not a miss.

| stage | entries |
| --- | --- |
| out of scope | 0 |
| not run | 0 |
| built failed | 0 |
| no stable product | 1 |
| no barrier | 0 |
| barrierless, product reached | 6 |
| gate failed | 0 |
| endpoints failed | 1 |
| another reaction | 1 |
| hit | 6 |
| limit | 0 |
| job failed | 3 |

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
| CCl.[C-]#N | 1 | 1 | 1 |
| CCl.[SH-] | 1 | 1 | 1 |
| COC(C)=O.[OH-] | 1 | 1 | 0 |
| COC=O.[OH-] | 1 | 1 | 0 |
| C1CO1.[OH-] | 1 | 1 | 1 |
| C1CO1.[SH-] | 1 | 1 | 0 |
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
| C=O.[OH-] | S1 | set |  | 66.0 s | barrierless, product reached | none |
| CC=O.[OH-] | S2 | set | 0 3 | 118.0 s | hit | S2 at ec-1/ts |
| CC(C)=O.[OH-] | S3 | set | 0 3 | 36.6 s | barrierless, product reached | none |
| C=O.[O-]O | S4 | set |  | 169.6 s | job failed | none |
| CC=O.[O-]O | S5 | set |  | 124.6 s | job failed | none |
| CC(C)=O.[O-]O | S6 | set |  | 124.6 s | job failed | none |
| CCl.[OH-] | S7 | set | 0 2 | 124.3 s | hit | S7 at ec-1/ts |
| CBr.[OH-] | S8 | set | 0 2 | 116.8 s | hit | S8 at ec-1/ts |
| CCl.[C-]#N | S9 | set | 0 2 | 175.2 s | hit | S9 at ec-1/ts |
| CCl.[SH-] | S10 | set | 0 2 | 153.9 s | hit | S10 at ec-1/ts |
| COC(C)=O.[OH-] | S11 | set | 0 4 | 67.1 s | barrierless, product reached | none |
| COC=O.[OH-] | S12 | set |  | 99.8 s | barrierless, product reached | none |
| C1CO1.[OH-] | S13 | set | 0 2 | 149.5 s | hit | S13 at ec-1/ts |
| C1CO1.[SH-] | S14 | set | 0 2 | 134.3 s | endpoints failed | none |
| C=CC=O.C[S-] | S15 | set |  | 234.6 s | barrierless, product reached | none |
| C=CC(C)=O.[C-]#N | S16 | set | 0 2 | 317.5 s | another reaction | none |
| C=O.N | S17 | set | 0 4 | 105.2 s | barrierless, product reached | none |
| CC=O.CN | S18 | set | 1 8 | 120.0 s | no stable product | none |

## The agent arm's questions

none: the agent arm was not run.

## Another reaction

| entry | reactant pair | sibling | same products | TS | formed | broken |
| --- | --- | --- | --- | --- | --- | --- |
| S16 | C=CC(C)=O.[C-]#N | none | yes | ec-2/ts | C-C, C-H | C-H |

## The gap between the arms

the agent arm was not run, so there is no gap to show

## Earlier records

| row | this record |
| --- | --- |
| in scope | 18 |
| built | 18 |
| a stable Target complex | 8 |
| a passing TS | 8 |
| the reference's products | 7 |
| hit | 6 |
| out of scope | 0 |
| not run | 0 |
| built failed | 0 |
| no stable product | 1 |
| no barrier | 0 |
| barrierless, product reached | 6 |
| gate failed | 0 |
| endpoints failed | 1 |
| another reaction | 1 |
| limit | 0 |
| job failed | 3 |

## Terms

The procedure arm is given each entry's Bond-change set (`propose --mapped`), and the agent arm neither that nor the product. This set is chemchi's own solution-phase data, run under ALPB(water) and scored by bond changes alone: no reference energies and no TS-tools figure.

The record holds outcomes, stages, counts, bond-change signatures and wall times only: no energy, geometry, frequency or ORCA output text.
