# The benchmark record

- date: 2026-10-30
- orcamon revision: 7c8caf9
- reaction.md revision: 7c8caf9
- the set's commit: c1ba9cdd124f1fc4bbef4fee8cdd410e5703cfdc
- ORCA: 6.1.1
- xtb: 6.7.1
- CREST: 3.0.2
- driver and model: the procedure arm (no model), the NEB-TS guessed from the push's peak
- cores: 8
- wall-clock limit per run: 12.0
- solvent: none: TS-tools' `run_ts_searcher.py` defaults `--solvent` to None at the set's commit, and the reference reactions are gas-phase

## The procedure arm

the set route: the mapped reaction (`propose --mapped`)

| funnel | count |
| --- | --- |
| in scope | 59 |
| built | 59 |
| a stable Target complex | 59 |
| a passing TS | 58 |
| the reference's products | 57 |
| hit | 52 |
| the level's answer | 52 |

`the level's answer` counts the entries whose run ended in what the level says about the planned reaction: `hit`, `barrierless, product reached` or `no stable product`. A reaction that has no barrier, or no stable product, at this level is answered, not missed, even where the reference gives a barrier; every other stage is a chain failure. `no barrier` is not counted: the chain does not confirm the product there.

### Stages

| stage | entries |
| --- | --- |
| out of scope | 27 |
| not run | 0 |
| built failed | 0 |
| no stable product | 0 |
| no barrier | 0 |
| barrierless, product reached | 0 |
| gate failed | 1 |
| endpoints failed | 0 |
| another reaction | 6 |
| hit | 52 |
| limit | 0 |
| job failed | 0 |

The unimolecular entries, out of scope:

| entry | reason |
| --- | --- |
| R12 | one reactant |
| R31 | one reactant |
| R33 | one reactant |
| R34 | one reactant |
| R36 | one reactant |
| R37 | one reactant |
| R39 | one reactant |
| R42 | one reactant |
| R43 | one reactant |
| R44 | one reactant |
| R45 | one reactant |
| R46 | one reactant |
| R48 | one reactant |
| R53 | one reactant |
| R62 | one reactant |
| R63 | one reactant |
| R64 | one reactant |
| R65 | one reactant |
| R67 | one reactant |
| R70 | one reactant |
| R71 | one reactant |
| R72 | one reactant |
| R74 | one reactant |
| R86 | one reactant |
| R97 | one reactant |
| R98 | one reactant |
| R99 | one reactant |

## The procedure arm, given the product

the given-product route: `propose --product` with the unmapped reference product, option 1

| funnel | count |
| --- | --- |
| in scope | 59 |
| built | 0 |
| a stable Target complex | 0 |
| a passing TS | 0 |
| the reference's products | 0 |
| hit | 0 |
| the level's answer | 0 |

### Stages, given the product

| stage | entries |
| --- | --- |
| out of scope | 27 |
| not run | 59 |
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
| reactant pairs | 14 |
| built | 0 |
| a planned reference reaction | 0 |
| a passing TS | 0 |
| hit | 0 |

### Stages, per reactant pair

| stage | reactant pairs |
| --- | --- |
| out of scope | 0 |
| not run | 14 |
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
| [BH2-]=[NH2+].[BH2-]=[NH2+] | 6 | 6 | 6 |
| [BH2-]=[NH2+].[BH3-][NH3+] | 2 | 2 | 1 |
| C=CO.C=O | 11 | 11 | 8 |
| CCOC(=O)C(F)(F)F.N | 2 | 2 | 1 |
| C=O.N | 3 | 3 | 3 |
| C/C=C(\C)O.O | 6 | 6 | 6 |
| C=O.CO | 6 | 6 | 6 |
| C=C.CPC | 1 | 1 | 1 |
| [H][H].[SiH2] | 1 | 1 | 1 |
| C=C(C)C.O | 1 | 1 | 1 |
| C=C.C=CC=C | 12 | 10 | 11 |
| C1CO1.CP(C)C | 1 | 1 | 1 |
| C/C=C/CO.O=S(Cl)Cl | 4 | 3 | 4 |
| C/C=C\C.CC(=O)OO | 3 | 3 | 2 |

## By bond-change signature

| bond changes | entries | hits |
| --- | --- | --- |
| 0 formed between the partners, 0 formed within them, 0 broken between, 1 broken within; hydrogen does not move | 1 | 0 |
| 0 formed between the partners, 1 formed within them, 0 broken between, 0 broken within; hydrogen does not move | 1 | 0 |
| 0 formed between the partners, 1 formed within them, 0 broken between, 1 broken within; hydrogen does not move | 2 | 0 |
| 0 formed between the partners, 1 formed within them, 0 broken between, 1 broken within; hydrogen moves | 11 | 0 |
| 0 formed between the partners, 1 formed within them, 0 broken between, 2 broken within; hydrogen does not move | 3 | 0 |
| 0 formed between the partners, 1 formed within them, 0 broken between, 2 broken within; hydrogen moves | 5 | 0 |
| 0 formed between the partners, 2 formed within them, 0 broken between, 1 broken within; hydrogen does not move | 2 | 0 |
| 0 formed between the partners, 2 formed within them, 0 broken between, 1 broken within; hydrogen moves | 2 | 0 |
| 2 formed between the partners, 0 formed within them, 0 broken between, 0 broken within; hydrogen does not move | 2 | 2 |
| 2 formed between the partners, 0 formed within them, 0 broken between, 1 broken within; hydrogen does not move | 6 | 5 |
| 2 formed between the partners, 0 formed within them, 0 broken between, 1 broken within; hydrogen moves | 24 | 23 |
| 2 formed between the partners, 0 formed within them, 0 broken between, 2 broken within; hydrogen moves | 17 | 15 |
| 2 formed between the partners, 0 formed within them, 0 broken between, 3 broken within; hydrogen moves | 2 | 2 |
| 2 formed between the partners, 1 formed within them, 0 broken between, 0 broken within; hydrogen does not move | 1 | 1 |
| 2 formed between the partners, 1 formed within them, 0 broken between, 1 broken within; hydrogen moves | 4 | 2 |
| 2 formed between the partners, 1 formed within them, 0 broken between, 2 broken within; hydrogen moves | 3 | 2 |

## Per run

| reactant pair | run | given | reacting pair | wall time | verdict | hit |
| --- | --- | --- | --- | --- | --- | --- |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | R1 | set | 7 0 | 255.5 s | hit | R1 at ec-1/ts |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | R2 | set | 7 0 | 206.8 s | hit | R2 at ec-1/ts |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | R3 | set | 0 7 | 188.4 s | hit | R3 at ec-1/ts |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | R4 | set | 7 2 | 331.0 s | hit | R4 at ec-1/ts |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | R5 | set | 1 10 | 319.5 s | hit | R5 at ec-1/ts |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | R7 | set | 0 6 | 205.7 s | hit | R7 at ec-1/ts |
| [BH2-]=[NH2+].[BH3-][NH3+] | R8 | set | 0 7 | 244.2 s | gate failed | none |
| [BH2-]=[NH2+].[BH3-][NH3+] | R13 | set | 1 11 | 283.1 s | hit | R13 at ec-1/ts |
| C=CO.C=O | R17 | set | 5 0 | 211.1 s | another reaction | none |
| C=CO.C=O | R18 | set | 5 0 | 176.2 s | hit | R18 at ec-1/ts |
| C=CO.C=O | R19 | set | 4 0 | 151.2 s | hit | R19 at ec-1/ts |
| C=CO.C=O | R21 | set | 6 0 | 187.5 s | hit | R21 at ec-1/ts |
| C=CO.C=O | R23 | set | 5 0 | 198.2 s | hit | R23 at ec-1/ts |
| C=CO.C=O | R24 | set | 5 1 | 151.8 s | hit | R24 at ec-1/ts |
| C=CO.C=O | R25 | set | 6 0 | 168.2 s | hit | R25 at ec-1/ts |
| C=CO.C=O | R26 | set | 9 0 | 256.9 s | hit | R26 at ec-1/ts |
| C=CO.C=O | R27 | set | 6 3 | 293.9 s | another reaction | none |
| C=CO.C=O | R28 | set | 5 0 | 222.4 s | another reaction | none |
| C=CO.C=O | R29 | set | 4 1 | 157.4 s | hit | R29 at ec-1/ts |
| CCOC(=O)C(F)(F)F.N | R30 | set | 5 0 | 587.2 s | another reaction | none |
| CCOC(=O)C(F)(F)F.N | R32 | set | 7 0 | 361.7 s | hit | R32 at ec-1/ts |
| C=O.N | R38 | set | 0 7 | 195.2 s | hit | R38 at ec-1/ts |
| C=O.N | R40 | set | 1 4 | 152.3 s | hit | R40 at ec-1/ts |
| C=O.N | R41 | set | 0 4 | 117.2 s | hit | R41 at ec-1/ts |
| C/C=C(\C)O.O | R47 | set | 5 0 | 121.5 s | hit | R47 at ec-1/ts |
| C/C=C(\C)O.O | R49 | set | 4 0 | 176.8 s | hit | R49 at ec-1/ts |
| C/C=C(\C)O.O | R50 | set | 7 1 | 230.1 s | hit | R50 at ec-1/ts |
| C/C=C(\C)O.O | R51 | set | 5 0 | 163.3 s | hit | R51 at ec-1/ts |
| C/C=C(\C)O.O | R52 | set | 4 1 | 250.4 s | hit | R52 at ec-1/ts |
| C/C=C(\C)O.O | R55 | set | 4 0 | 242.5 s | hit | R55 at ec-1/ts |
| C=O.CO | R56 | set | 0 5 | 166.1 s | hit | R56 at ec-1/ts |
| C=O.CO | R57 | set | 0 5 | 167.0 s | hit | R57 at ec-1/ts |
| C=O.CO | R58 | set | 0 6 | 265.3 s | hit | R58 at ec-1/ts |
| C=O.CO | R59 | set | 0 9 | 229.5 s | hit | R59 at ec-1/ts |
| C=O.CO | R60 | set | 2 9 | 268.1 s | hit | R60 at ec-1/ts |
| C=O.CO | R61 | set | 0 4 | 184.2 s | hit | R61 at ec-1/ts |
| C=C.CPC | R66 | set | 1 7 | 173.4 s | hit | R66 at ec-1/ts |
| [H][H].[SiH2] | R69 | set | 2 0 | 124.1 s | hit | R69 at ec-1/ts |
| C=C(C)C.O | R73 | set | 4 0 | 144.6 s | hit | R73 at ec-1/ts |
| C=C.C=CC=C | R75 | set | 6 0 | 294.3 s | hit | R75 at ec-1/ts |
| C=C.C=CC=C | R76 | set | 6 0 | 311.0 s | hit | R76 at ec-1/ts |
| C=C.C=CC=C | R77 | set | 9 1 | 277.9 s | hit | R77 at ec-1/ts |
| C=C.C=CC=C | R78 | set | 9 1 | 273.5 s | hit | R78 at ec-1/ts |
| C=C.C=CC=C | R79 | set | 7 0 | 283.0 s | hit | R79 at ec-1/ts |
| C=C.C=CC=C | R80 | set | 6 1 | 302.2 s | hit | R81 at ec-1/ts |
| C=C.C=CC=C | R82 | set | 9 1 | 352.2 s | another reaction | none |
| C=C.C=CC=C | R83 | set | 9 0 | 293.4 s | hit | R87 at ec-1/ts |
| C=C.C=CC=C | R84 | set | 7 1 | 345.9 s | hit | R84 at ec-1/ts |
| C=C.C=CC=C | R85 | set | 6 4 | 471.6 s | hit | R85 at ec-1/ts |
| C1CO1.CP(C)C | R88 | set | 8 0 | 187.8 s | hit | R88 at ec-1/ts |
| C/C=C/CO.O=S(Cl)Cl | R89 | set | 5 0 | 681.2 s | hit | R89 at ec-1/ts |
| C/C=C/CO.O=S(Cl)Cl | R91 | set | 8 1 | 583.8 s | hit | R91 at ec-1/ts |
| C/C=C/CO.O=S(Cl)Cl | R92 | set | 5 0 | 634.5 s | hit | R93 at ec-1/ts |
| C/C=C\C.CC(=O)OO | R100 | set | 10 1 | 285.7 s | hit | R100 at ec-1/ts |
| C/C=C\C.CC(=O)OO | R101 | set | 11 2 | 361.5 s | another reaction | none |
| C/C=C\C.CC(=O)OO | R102 | set | 10 4 | 276.5 s | hit | R102 at ec-1/ts |

## The agent arm's questions

none: the agent arm was not run.

## Another reaction

| entry | reactant pair | sibling | same products | TS | formed | broken |
| --- | --- | --- | --- | --- | --- | --- |
| R17 | C=CO.C=O | none | yes | ec-1/ts | C-C, C-H | C-C, C-H |
| R27 | C=CO.C=O | none | yes | ec-1/ts | C-H | O-H |
| R28 | C=CO.C=O | none | yes | ec-1/ts | C-H, C-O | C-H |
| R30 | CCOC(=O)C(F)(F)F.N | none | yes | ec-1/ts | H-O, N-C | C-O, N-H |
| R82 | C=C.C=CC=C | none | no | ec-2/ts | none | none |
| R101 | C/C=C\C.CC(=O)OO | none | yes | ec-1/ts | C-H, C-H, O-O | C-H, O-H |

## The gap between the arms

the agent arm was not run, so there is no gap to show

## Earlier records

| row | this record |
| --- | --- |
| in scope | 59 |
| built | 59 |
| a stable Target complex | 59 |
| a passing TS | 58 |
| the reference's products | 57 |
| hit | 52 |
| the level's answer | 52 |
| out of scope | 27 |
| not run | 0 |
| built failed | 0 |
| no stable product | 0 |
| no barrier | 0 |
| barrierless, product reached | 0 |
| gate failed | 1 |
| endpoints failed | 0 |
| another reaction | 6 |
| limit | 0 |
| job failed | 0 |

## Terms

TS-tools is given the product: its mapped reaction SMILES names what forms, and the procedure arm is given it too (`propose --mapped`). The agent arm is given neither, just the two partners. TS-tools reports "a success rate of 95% already at xTB level of theory" on its mono- and bimolecular benchmark (Stuyver, J. Comput. Chem. 2024, 45, 2308), a figure that includes the 27 unimolecular reactions this benchmark leaves out. No TS-tools run was made here: its figure is quoted, not reproduced.

The record holds outcomes, stages, counts, bond-change signatures and wall times only: no energy, geometry, frequency or ORCA output text.
