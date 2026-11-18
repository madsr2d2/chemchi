# The benchmark record

- date: 2026-10-26
- chemchi revision: 8902737
- reaction.md revision: 8902737
- the set's commit: c1ba9cdd124f1fc4bbef4fee8cdd410e5703cfdc
- ORCA: 6.1.1
- xtb: 6.7.1
- CREST: 3.0.2
- driver and model: the procedure arm (no model)
- cores: 8
- wall-clock limit per run: 12.0
- solvent: none: TS-tools' `run_ts_searcher.py` defaults `--solvent` to None at the set's commit, and the reference reactions are gas-phase

## The procedure arm

| funnel | count |
| --- | --- |
| in scope | 59 |
| built | 58 |
| a coarse barrier | 34 |
| a passing TS | 32 |
| hit | 9 |

### Miss stages

| stage | entries |
| --- | --- |
| out of scope | 27 |
| not run | 0 |
| built failed | 1 |
| no barrier | 24 |
| gate failed | 1 |
| endpoints failed | 3 |
| another reaction | 20 |
| hit | 9 |
| limit | 0 |
| job failed | 1 |

The 27 unimolecular entries, out of scope:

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

## The agent arm

| funnel | count |
| --- | --- |
| reactant pairs | 14 |
| built | 0 |
| a coarse barrier | 0 |
| a passing TS | 0 |
| reached a reference reaction | 0 |

### Stages, per reactant pair

| stage | reactant pairs |
| --- | --- |
| out of scope | 0 |
| not run | 14 |
| built failed | 0 |
| no barrier | 0 |
| gate failed | 0 |
| endpoints failed | 0 |
| another reaction | 0 |
| hit | 0 |
| limit | 0 |
| job failed | 0 |

## By reactant pair

| reactant pair | entries | runs | hits |
| --- | --- | --- | --- |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | 6 | 6 | 0 |
| [BH2-]=[NH2+].[BH3-][NH3+] | 2 | 4 | 0 |
| C=CO.C=O | 11 | 12 | 2 |
| CCOC(=O)C(F)(F)F.N | 2 | 4 | 0 |
| C=O.N | 3 | 5 | 0 |
| C/C=C(\C)O.O | 6 | 8 | 1 |
| C=O.CO | 6 | 9 | 1 |
| C=C.CPC | 1 | 2 | 0 |
| [H][H].[SiH2] | 1 | 1 | 0 |
| C=C(C)C.O | 1 | 2 | 1 |
| C=C.C=CC=C | 12 | 6 | 1 |
| C1CO1.CP(C)C | 1 | 2 | 0 |
| C/C=C/CO.O=S(Cl)Cl | 4 | 5 | 3 |
| C/C=C\C.CC(=O)OO | 3 | 5 | 0 |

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
| 2 formed between the partners, 0 formed within them, 0 broken between, 0 broken within; hydrogen does not move | 2 | 1 |
| 2 formed between the partners, 0 formed within them, 0 broken between, 1 broken within; hydrogen does not move | 6 | 2 |
| 2 formed between the partners, 0 formed within them, 0 broken between, 1 broken within; hydrogen moves | 24 | 4 |
| 2 formed between the partners, 0 formed within them, 0 broken between, 2 broken within; hydrogen moves | 17 | 2 |
| 2 formed between the partners, 0 formed within them, 0 broken between, 3 broken within; hydrogen moves | 2 | 0 |
| 2 formed between the partners, 1 formed within them, 0 broken between, 0 broken within; hydrogen does not move | 1 | 0 |
| 2 formed between the partners, 1 formed within them, 0 broken between, 1 broken within; hydrogen moves | 4 | 0 |
| 2 formed between the partners, 1 formed within them, 0 broken between, 2 broken within; hydrogen moves | 3 | 0 |

## Per run

| reactant pair | reacting pair | wall time | verdict | hit |
| --- | --- | --- | --- | --- |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | 1 6 | 266.7 s | endpoints failed | none |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | 0 9 | 192.6 s | no barrier | none |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | 1 9 | 290.9 s | another reaction | none |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | 1 10 | 220.0 s | no barrier | none |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | 4 6 | 205.0 s | no barrier | none |
| [BH2-]=[NH2+].[BH2-]=[NH2+] | 0 6 | 205.5 s | endpoints failed | none |
| [BH2-]=[NH2+].[BH3-][NH3+] | 0 7 | 115.8 s | no barrier | none |
| [BH2-]=[NH2+].[BH3-][NH3+] | 1 6 | 191.6 s | job failed | none |
| [BH2-]=[NH2+].[BH3-][NH3+] | 1 11 | 191.2 s | no barrier | none |
| [BH2-]=[NH2+].[BH3-][NH3+] | 4 10 | 161.1 s | no barrier | none |
| C=CO.C=O | 0 5 | 85.5 s | no barrier | none |
| C=CO.C=O | 1 10 | 175.6 s | no barrier | none |
| C=CO.C=O | 2 4 | 147.1 s | no barrier | none |
| C=CO.C=O | 0 4 | 135.0 s | hit | R19 at ec-1/ts |
| C=CO.C=O | 3 5 | 132.2 s | no barrier | none |
| C=CO.C=O | 0 6 | 189.0 s | another reaction | R25 at ec-1/ts/neb |
| C=CO.C=O | 1 9 | 129.8 s | no barrier | none |
| C=CO.C=O | 1 5 | 100.4 s | no barrier | none |
| C=CO.C=O | 0 9 | 115.4 s | no barrier | none |
| C=CO.C=O | 3 6 | 146.0 s | no barrier | none |
| C=CO.C=O | 0 10 | 145.3 s | no barrier | none |
| C=CO.C=O | 1 4 | 100.0 s | no barrier | none |
| CCOC(=O)C(F)(F)F.N | 3 6 | 458.2 s | another reaction | none |
| CCOC(=O)C(F)(F)F.N | 0 5 | 447.3 s | another reaction | none |
| CCOC(=O)C(F)(F)F.N | 0 7 | 314.4 s | no barrier | none |
| CCOC(=O)C(F)(F)F.N | 3 8 | 434.3 s | no barrier | none |
| C=O.N | 0 7 | 99.9 s | no barrier | none |
| C=O.N | 2 4 | 129.8 s | no barrier | none |
| C=O.N | 1 4 | 137.1 s | another reaction | none |
| C=O.N | 0 4 | 84.9 s | no barrier | none |
| C=O.N | 1 6 | 115.2 s | no barrier | none |
| C/C=C(\C)O.O | 2 4 | 117.9 s | no barrier | none |
| C/C=C(\C)O.O | 0 5 | 154.4 s | hit | R47 at ec-1/ts |
| C/C=C(\C)O.O | 0 4 | 86.1 s | no barrier | none |
| C/C=C(\C)O.O | 2 5 | 115.8 s | no barrier | none |
| C/C=C(\C)O.O | 1 7 | 115.2 s | no barrier | none |
| C/C=C(\C)O.O | 0 15 | 130.1 s | no barrier | none |
| C/C=C(\C)O.O | 0 14 | 130.6 s | no barrier | none |
| C/C=C(\C)O.O | 1 15 | 115.8 s | no barrier | none |
| C=O.CO | 0 5 | 85.6 s | no barrier | none |
| C=O.CO | 1 4 | 154.5 s | another reaction | none |
| C=O.CO | 1 9 | 145.2 s | no barrier | none |
| C=O.CO | 0 6 | 213.2 s | hit | R58 at ec-1/ts |
| C=O.CO | 0 9 | 130.1 s | no barrier | none |
| C=O.CO | 1 6 | 114.9 s | no barrier | none |
| C=O.CO | 3 5 | 145.3 s | no barrier | none |
| C=O.CO | 2 9 | 160.4 s | job failed | none |
| C=O.CO | 0 4 | 85.3 s | no barrier | none |
| C=C.CPC | 1 7 | 100.0 s | no barrier | none |
| C=C.CPC | 0 9 | 145.6 s | no barrier | none |
| [H][H].[SiH2] |  | 69.9 s | built failed | none |
| C=C(C)C.O | 2 3 | 99.9 s | no barrier | none |
| C=C(C)C.O | 0 4 | 126.2 s | hit | R73 at ec-1/ts |
| C=C.C=CC=C | 0 6 | 267.0 s | hit | R75 at ec-2/ts |
| C=C.C=CC=C | 1 8 | 194.0 s | no barrier | none |
| C=C.C=CC=C | 1 15 | 374.0 s | no barrier | none |
| C=C.C=CC=C | 3 6 | 329.3 s | no barrier | none |
| C=C.C=CC=C | 2 7 | 329.0 s | no barrier | none |
| C=C.C=CC=C | 1 12 | 329.0 s | no barrier | none |
| C1CO1.CP(C)C | 1 8 | 161.1 s | gate failed | none |
| C1CO1.CP(C)C | 2 8 | 100.0 s | no barrier | none |
| C/C=C/CO.O=S(Cl)Cl | 0 5 | 489.0 s | another reaction | none |
| C/C=C/CO.O=S(Cl)Cl | 0 12 | 629.1 s | no barrier | none |
| C/C=C/CO.O=S(Cl)Cl | 1 8 | 358.8 s | no barrier | none |
| C/C=C/CO.O=S(Cl)Cl | 2 16 | 644.8 s | hit | R91 at ec-1/ts |
| C/C=C/CO.O=S(Cl)Cl | 0 6 | 491.9 s | hit | R93 at ec-1/ts |
| C/C=C\C.CC(=O)OO | 1 10 | 212.8 s | another reaction | none |
| C/C=C\C.CC(=O)OO | 2 17 | 206.5 s | no barrier | none |
| C/C=C\C.CC(=O)OO | 1 16 | 178.0 s | no barrier | none |
| C/C=C\C.CC(=O)OO | 2 11 | 259.1 s | another reaction | none |
| C/C=C\C.CC(=O)OO | 4 10 | 234.3 s | endpoints failed | none |

## The agent arm's questions

none: the agent arm was not run.

## Another reaction

| entry | reactant pair | TS | formed | broken |
| --- | --- | --- | --- | --- |
| R2 | [BH2-]=[NH2+].[BH2-]=[NH2+] | ec-1/ts | B-H, N-H | B-H, N-H |
| R4 | [BH2-]=[NH2+].[BH2-]=[NH2+] | ec-1/ts | B-H, N-H | B-H, N-H |
| R7 | [BH2-]=[NH2+].[BH2-]=[NH2+] | ec-1/ts | B-H, N-H | B-H, N-H |
| R21 | C=CO.C=O | ec-1/ts/neb | C-O, O-H | O-H |
| R24 | C=CO.C=O | ec-1/ts/neb | C-O, O-H | O-H |
| R30 | CCOC(=O)C(F)(F)F.N | ec-2/ts | H-O, N-C | N-H, O-C |
| R30 | CCOC(=O)C(F)(F)F.N | ec-1/ts/neb | H-O, N-C | C-O, N-H |
| R40 | C=O.N | ec-1/ts | C-N, H-H, O-N | N-H, N-H |
| R51 | C/C=C(\C)O.O | ec-1/ts | H-C, O-C | O-H |
| R56 | C=O.CO | ec-1/ts | C-O, H-H, O-C | C-H, O-H |
| R76 | C=C.C=CC=C | ec-2/ts | C-C, C-C | none |
| R77 | C=C.C=CC=C | ec-2/ts | C-C, C-C | none |
| R78 | C=C.C=CC=C | ec-2/ts | C-C, C-C | none |
| R80 | C=C.C=CC=C | ec-2/ts | C-C, C-C | none |
| R81 | C=C.C=CC=C | ec-2/ts | C-C, C-C | none |
| R82 | C=C.C=CC=C | ec-2/ts | C-C, C-C | none |
| R83 | C=C.C=CC=C | ec-2/ts | C-C, C-C | none |
| R87 | C=C.C=CC=C | ec-2/ts | C-C, C-C | none |
| R89 | C/C=C/CO.O=S(Cl)Cl | ec-2/ts | Cl-C, O-C | S-Cl |
| R92 | C/C=C/CO.O=S(Cl)Cl | ec-2/ts | Cl-C, O-C | S-Cl |
| R93 | C/C=C/CO.O=S(Cl)Cl | ec-2/ts | Cl-C, O-C | S-Cl |
| R100 | C/C=C\C.CC(=O)OO | ec-1/ts | C-C, O-H | C-H |
| R101 | C/C=C\C.CC(=O)OO | ec-1/ts | H-C, O-C | C-H |

## The gap between the arms

the agent arm was not run, so there is no gap to show

## Terms

TS-tools is given the product: its mapped reaction SMILES names what forms. The procedure arm is given the reacting pair only. The agent arm is given neither, just the two partners. TS-tools reports "a success rate of 95% already at xTB level of theory" on its mono- and bimolecular benchmark (Stuyver, J. Comput. Chem. 2024, 45, 2308), a figure that includes the 27 unimolecular reactions this benchmark leaves out. No TS-tools run was made here: its figure is quoted, not reproduced.

The record holds outcomes, stages, counts, bond-change signatures and wall times only: no energy, geometry, frequency or ORCA output text.
