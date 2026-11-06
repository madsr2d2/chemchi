# The benchmark record

- date: 2026-10-30
- orcamon revision: 1d6c1da
- explore.md revision: 7c8caf9
- the set's commit: c1ba9cdd124f1fc4bbef4fee8cdd410e5703cfdc
- ORCA: 6.1.1
- xtb: 6.7.1
- CREST: 3.0.2
- driver and model: the procedure arm (no model)
- cores: 8
- wall-clock limit per run: 12.0
- solvent: none: TS-tools' `run_ts_searcher.py` defaults `--solvent` to None at the set's commit, and the reference reactions are gas-phase

## The procedure arm

the set route: the mapped reaction (`propose --mapped`)

| funnel | count |
| --- | --- |
| in scope | 86 |
| built | 59 |
| a stable Target complex | 59 |
| a passing TS | 58 |
| the reference's products | 56 |
| hit | 53 |
| the level's answer | 53 |

`the level's answer` counts the entries whose run ended in what the level says about the planned reaction: `hit`, `barrierless, product reached` or `no stable product`. A reaction that has no barrier, or no stable product, at this level is answered, not missed, even where the reference gives a barrier; every other stage is a chain failure. `no barrier` is not counted: the chain does not confirm the product there.

### Stages

| stage | entries |
| --- | --- |
| out of scope | 0 |
| not applicable | 27 |
| not run | 0 |
| job failed | 0 |
| built failed | 0 |
| no stable product | 0 |
| no barrier | 0 |
| barrierless, product reached | 0 |
| gate failed | 1 |
| endpoints failed | 0 |
| another reaction | 5 |
| hit | 53 |
| limit | 0 |

No entry is out of scope.

The one-molecule entries, not applicable to the procedure and given-product arms:

| entry | reason |
| --- | --- |
| R12 | one molecule: the mapped-set and given-product arms need two partners |
| R31 | one molecule: the mapped-set and given-product arms need two partners |
| R33 | one molecule: the mapped-set and given-product arms need two partners |
| R34 | one molecule: the mapped-set and given-product arms need two partners |
| R36 | one molecule: the mapped-set and given-product arms need two partners |
| R37 | one molecule: the mapped-set and given-product arms need two partners |
| R39 | one molecule: the mapped-set and given-product arms need two partners |
| R42 | one molecule: the mapped-set and given-product arms need two partners |
| R43 | one molecule: the mapped-set and given-product arms need two partners |
| R44 | one molecule: the mapped-set and given-product arms need two partners |
| R45 | one molecule: the mapped-set and given-product arms need two partners |
| R46 | one molecule: the mapped-set and given-product arms need two partners |
| R48 | one molecule: the mapped-set and given-product arms need two partners |
| R53 | one molecule: the mapped-set and given-product arms need two partners |
| R62 | one molecule: the mapped-set and given-product arms need two partners |
| R63 | one molecule: the mapped-set and given-product arms need two partners |
| R64 | one molecule: the mapped-set and given-product arms need two partners |
| R65 | one molecule: the mapped-set and given-product arms need two partners |
| R67 | one molecule: the mapped-set and given-product arms need two partners |
| R70 | one molecule: the mapped-set and given-product arms need two partners |
| R71 | one molecule: the mapped-set and given-product arms need two partners |
| R72 | one molecule: the mapped-set and given-product arms need two partners |
| R74 | one molecule: the mapped-set and given-product arms need two partners |
| R86 | one molecule: the mapped-set and given-product arms need two partners |
| R97 | one molecule: the mapped-set and given-product arms need two partners |
| R98 | one molecule: the mapped-set and given-product arms need two partners |
| R99 | one molecule: the mapped-set and given-product arms need two partners |

## The exploration line

the exploration line: `propose --enumerate` and `orcamon explore`, no Search region, bounds 2/2/5, ceiling +250 and K = 10 per docking

| funnel | count |
| --- | --- |
| Candidates | 0 |
| stable | 0 |
| under the ceiling | 0 |
| pushed | 0 |
| reached the product | 0 |
| NEB-TS | 0 |
| TS found | 0 |
| reference reached | 0 |

### Exploration, per reactant pair

| reactant pair | entries | references reached | Candidates | CPU time |
| --- | --- | --- | --- | --- |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | 6 | 0 | 0 | not recorded |
| [BH2-]=[NH2+].[BH3-][NH3+] | 2 | 0 | 0 | not recorded |
| [BH3-][NH3+] | 1 | 0 | 0 | not recorded |
| C=CO.C=O | 11 | 0 | 0 | not recorded |
| CCOC(=O)C(F)(F)F.N | 2 | 0 | 0 | not recorded |
| CCOC(=O)C(F)(F)F | 1 | 0 | 0 | not recorded |
| CC=O | 1 | 0 | 0 | not recorded |
| CC | 1 | 0 | 0 | not recorded |
| FC(F)(F)[C@]1(F)OC1(F)F | 2 | 0 | 0 | not recorded |
| C=O.N | 3 | 0 | 0 | not recorded |
| C=O | 1 | 0 | 0 | not recorded |
| C/C=C(\C)O | 7 | 0 | 0 | not recorded |
| C/C=C(\C)O.O | 6 | 0 | 0 | not recorded |
| C=O.CO | 6 | 0 | 0 | not recorded |
| C/C=N/C | 5 | 0 | 0 | not recorded |
| C=C.CPC | 1 | 0 | 0 | not recorded |
| C=CC | 1 | 0 | 0 | not recorded |
| [H][H].[SiH2] | 1 | 0 | 0 | not recorded |
| O=S(=O)(Cl)Cl | 1 | 0 | 0 | not recorded |
| C=CO | 1 | 0 | 0 | not recorded |
| C=C(C)C.O | 1 | 0 | 0 | not recorded |
| C[C@H]1C=C[C@@H]1C | 1 | 0 | 0 | not recorded |
| C=C.C=CC=C | 12 | 0 | 0 | not recorded |
| C=CC=C | 1 | 0 | 0 | not recorded |
| C1CO1.CP(C)C | 1 | 0 | 0 | not recorded |
| C/C=C/CO.O=S(Cl)Cl | 4 | 0 | 0 | not recorded |
| C=CCOc1ccccc1 | 2 | 0 | 0 | not recorded |
| CC(=O)OO | 1 | 0 | 0 | not recorded |
| C/C=C\C.CC(=O)OO | 3 | 0 | 0 | not recorded |

## The procedure arm, given the product

the given-product route: `propose --product` with the unmapped reference product, option 1

| funnel | count |
| --- | --- |
| in scope | 86 |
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
| not applicable | 27 |
| not run | 59 |
| job failed | 0 |
| built failed | 0 |
| no stable product | 0 |
| no barrier | 0 |
| barrierless, product reached | 0 |
| gate failed | 0 |
| endpoints failed | 0 |
| another reaction | 0 |
| hit | 0 |
| limit | 0 |

## The agent arm

| funnel | count |
| --- | --- |
| reactant pairs | 29 |
| built | 0 |
| a planned reference reaction | 0 |
| a passing TS | 0 |
| hit | 0 |

### Stages, per reactant pair

| stage | reactant pairs |
| --- | --- |
| out of scope | 0 |
| not applicable | 0 |
| not run | 29 |
| job failed | 0 |
| built failed | 0 |
| no stable product | 0 |
| no barrier | 0 |
| barrierless, product reached | 0 |
| gate failed | 0 |
| endpoints failed | 0 |
| another reaction | 0 |
| hit | 0 |
| limit | 0 |

### The planned sets

none: the agent arm was not run.

## By reactant pair

| reactant pair | entries | runs | hits |
| --- | --- | --- | --- |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | 6 | 6 | 6 |
| [BH2-]=[NH2+].[BH3-][NH3+] | 2 | 2 | 1 |
| [BH3-][NH3+] | 1 | 0 | 0 |
| C=CO.C=O | 11 | 11 | 9 |
| CCOC(=O)C(F)(F)F.N | 2 | 2 | 1 |
| CCOC(=O)C(F)(F)F | 1 | 0 | 0 |
| CC=O | 1 | 0 | 0 |
| CC | 1 | 0 | 0 |
| FC(F)(F)[C@]1(F)OC1(F)F | 2 | 0 | 0 |
| C=O.N | 3 | 3 | 3 |
| C=O | 1 | 0 | 0 |
| C/C=C(\C)O | 7 | 0 | 0 |
| C/C=C(\C)O.O | 6 | 6 | 6 |
| C=O.CO | 6 | 6 | 6 |
| C/C=N/C | 5 | 0 | 0 |
| C=C.CPC | 1 | 1 | 1 |
| C=CC | 1 | 0 | 0 |
| [H][H].[SiH2] | 1 | 1 | 1 |
| O=S(=O)(Cl)Cl | 1 | 0 | 0 |
| C=CO | 1 | 0 | 0 |
| C=C(C)C.O | 1 | 1 | 1 |
| C[C@H]1C=C[C@@H]1C | 1 | 0 | 0 |
| C=C.C=CC=C | 12 | 10 | 11 |
| C=CC=C | 1 | 0 | 0 |
| C1CO1.CP(C)C | 1 | 1 | 1 |
| C/C=C/CO.O=S(Cl)Cl | 4 | 3 | 4 |
| C=CCOc1ccccc1 | 2 | 0 | 0 |
| CC(=O)OO | 1 | 0 | 0 |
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
| 2 formed between the partners, 0 formed within them, 0 broken between, 2 broken within; hydrogen moves | 17 | 16 |
| 2 formed between the partners, 0 formed within them, 0 broken between, 3 broken within; hydrogen moves | 2 | 2 |
| 2 formed between the partners, 1 formed within them, 0 broken between, 0 broken within; hydrogen does not move | 1 | 1 |
| 2 formed between the partners, 1 formed within them, 0 broken between, 1 broken within; hydrogen moves | 4 | 2 |
| 2 formed between the partners, 1 formed within them, 0 broken between, 2 broken within; hydrogen moves | 3 | 2 |

## Per run

| reactant pair | run | given | reacting pair | wall time | verdict | hit |
| --- | --- | --- | --- | --- | --- | --- |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | R1 | set | 7 0 | 253.9 s | hit | R1 at None |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | R2 | set | 7 0 | 236.5 s | hit | R2 at None |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | R3 | set | 0 7 | 197.7 s | hit | R3 at None |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | R4 | set | 7 2 | 315.1 s | hit | R4 at None |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | R5 | set | 1 10 | 304.2 s | hit | R5 at None |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | R7 | set | 0 6 | 191.0 s | hit | R7 at None |
| [BH2-]=[NH2+].[BH3-][NH3+] | R8 | set | 0 7 | 244.3 s | gate failed | none |
| [BH2-]=[NH2+].[BH3-][NH3+] | R13 | set | 1 11 | 283.8 s | hit | R13 at None |
| C=CO.C=O | R17 | set | 5 0 | 209.5 s | another reaction | none |
| C=CO.C=O | R18 | set | 5 0 | 225.8 s | hit | R18 at None |
| C=CO.C=O | R19 | set | 4 0 | 151.0 s | hit | R19 at None |
| C=CO.C=O | R21 | set | 6 0 | 186.3 s | hit | R21 at None |
| C=CO.C=O | R23 | set | 5 0 | 196.1 s | hit | R23 at None |
| C=CO.C=O | R24 | set | 5 1 | 153.5 s | hit | R24 at None |
| C=CO.C=O | R25 | set | 6 0 | 166.3 s | hit | R25 at None |
| C=CO.C=O | R26 | set | 9 0 | 269.9 s | hit | R26 at None |
| C=CO.C=O | R27 | set | 6 3 | 277.6 s | hit | R27 at None |
| C=CO.C=O | R28 | set | 5 0 | 207.5 s | another reaction | none |
| C=CO.C=O | R29 | set | 4 1 | 170.7 s | hit | R29 at None |
| CCOC(=O)C(F)(F)F.N | R30 | set | 5 0 | 573.6 s | another reaction | none |
| CCOC(=O)C(F)(F)F.N | R32 | set | 7 0 | 409.8 s | hit | R32 at None |
| C=O.N | R38 | set | 0 7 | 203.2 s | hit | R38 at None |
| C=O.N | R40 | set | 1 4 | 179.1 s | hit | R40 at None |
| C=O.N | R41 | set | 0 4 | 167.7 s | hit | R41 at None |
| C/C=C(\C)O.O | R47 | set | 5 0 | 203.9 s | hit | R47 at None |
| C/C=C(\C)O.O | R49 | set | 4 0 | 176.8 s | hit | R49 at None |
| C/C=C(\C)O.O | R50 | set | 7 1 | 218.0 s | hit | R50 at None |
| C/C=C(\C)O.O | R51 | set | 5 0 | 192.2 s | hit | R51 at None |
| C/C=C(\C)O.O | R52 | set | 4 1 | 232.8 s | hit | R52 at None |
| C/C=C(\C)O.O | R55 | set | 4 0 | 242.9 s | hit | R55 at None |
| C=O.CO | R56 | set | 0 5 | 150.7 s | hit | R56 at None |
| C=O.CO | R57 | set | 0 5 | 166.5 s | hit | R57 at None |
| C=O.CO | R58 | set | 0 6 | 255.3 s | hit | R58 at None |
| C=O.CO | R59 | set | 0 9 | 235.4 s | hit | R59 at None |
| C=O.CO | R60 | set | 2 9 | 363.2 s | hit | R60 at None |
| C=O.CO | R61 | set | 0 4 | 169.0 s | hit | R61 at None |
| C=C.CPC | R66 | set | 1 7 | 172.9 s | hit | R66 at None |
| [H][H].[SiH2] | R69 | set | 2 0 | 123.1 s | hit | R69 at None |
| C=C(C)C.O | R73 | set | 4 0 | 143.1 s | hit | R73 at None |
| C=C.C=CC=C | R75 | set | 6 0 | 278.6 s | hit | R75 at None |
| C=C.C=CC=C | R76 | set | 6 0 | 325.5 s | hit | R76 at None |
| C=C.C=CC=C | R77 | set | 9 1 | 311.8 s | hit | R77 at None |
| C=C.C=CC=C | R78 | set | 9 1 | 310.6 s | hit | R78 at None |
| C=C.C=CC=C | R79 | set | 8 1 | 278.7 s | hit | R79 at None |
| C=C.C=CC=C | R80 | set | 6 1 | 274.2 s | hit | R81 at None |
| C=C.C=CC=C | R82 | set | 9 1 | 326.9 s | another reaction | none |
| C=C.C=CC=C | R83 | set | 9 0 | 284.7 s | hit | R87 at None |
| C=C.C=CC=C | R84 | set | 7 1 | 385.7 s | hit | R84 at None |
| C=C.C=CC=C | R85 | set | 6 4 | 455.1 s | hit | R85 at None |
| C1CO1.CP(C)C | R88 | set | 8 0 | 186.3 s | hit | R88 at None |
| C/C=C/CO.O=S(Cl)Cl | R89 | set | 5 0 | 641.8 s | hit | R89 at None |
| C/C=C/CO.O=S(Cl)Cl | R91 | set | 8 1 | 462.6 s | hit | R91 at None |
| C/C=C/CO.O=S(Cl)Cl | R92 | set | 5 0 | 636.0 s | hit | R93 at None |
| C/C=C\C.CC(=O)OO | R100 | set | 10 1 | 284.4 s | hit | R100 at None |
| C/C=C\C.CC(=O)OO | R101 | set | 11 2 | 361.2 s | another reaction | none |
| C/C=C\C.CC(=O)OO | R102 | set | 10 4 | 290.3 s | hit | R102 at None |

## The agent arm's questions

none: the agent arm was not run.

## Another reaction

| entry | reactant pair | sibling | same products | TS | formed | broken |
| --- | --- | --- | --- | --- | --- | --- |
| R17 | C=CO.C=O | none | yes | ec-1/ts | C-C, C-H | C-C, C-H |
| R28 | C=CO.C=O | none | yes | ec-1/ts | C-H, C-O | C-H |
| R30 | CCOC(=O)C(F)(F)F.N | none | yes | ec-1/ts | H-O, N-C | C-O, N-H |
| R82 | C=C.C=CC=C | none | no | ec-1/ts | C-C, H-C | C-H |
| R101 | C/C=C\C.CC(=O)OO | none | no | ec-1/ts | O-C, O-H | C-H, O-O |

## The gap between the arms

the agent arm was not run, so there is no gap to show

## Earlier records

| row | this record | e833a9d | 0ab3690 | aad5591 |
| --- | --- | --- | --- | --- |
| in scope | 86 | 59 | 59 | 59 |
| built | 59 | 59 | 58 | 58 |
| a stable Target complex | 59 | 59 | — | — |
| a passing TS | 58 | 58 | 32 | 29 |
| the reference's products | 56 | 57 | — | — |
| hit | 53 | 54 | 9 | 2 |
| the level's answer | 53 | — | — | — |
| out of scope | 0 | 27 | 27 | 27 |
| not applicable | 27 | — | — | — |
| not run | 0 | 0 | 0 | 0 |
| job failed | 0 | 0 | 1 | 1 |
| built failed | 0 | 0 | 1 | 1 |
| no stable product | 0 | 0 | — | — |
| no barrier | 0 | 0 | 24 | 25 |
| barrierless, product reached | 0 | 0 | — | — |
| gate failed | 1 | 1 | 1 | 3 |
| endpoints failed | 0 | 0 | 3 | 21 |
| another reaction | 5 | 4 | 20 | 6 |
| limit | 0 | 0 | 0 | 0 |
| Candidates | 0 | — | — | — |
| stable | 0 | — | — | — |
| under the ceiling | 0 | — | — | — |
| pushed | 0 | — | — | — |
| reached the product | 0 | — | — | — |
| NEB-TS | 0 | — | — | — |
| TS found | 0 | — | — | — |
| reference reached | 0 | — | — | — |
| a coarse barrier | — | — | 34 | 33 |

## Terms

TS-tools is given the product: its mapped reaction SMILES names what forms, and the procedure arm is given it too (`propose --mapped`). The agent arm is given neither, just the two partners. TS-tools reports "a success rate of 95% already at xTB level of theory" on its mono- and bimolecular benchmark (Stuyver, J. Comput. Chem. 2024, 45, 2308), a figure that includes the 27 unimolecular reactions this benchmark leaves out. No TS-tools run was made here: its figure is quoted, not reproduced.

The record holds outcomes, stages, counts, bond-change signatures and wall times only: no energy, geometry, frequency or ORCA output text.
