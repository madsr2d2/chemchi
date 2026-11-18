# The first proposal's hit rate

- date: 2026-10-25
- model: deepseek/deepseek-flash
- RDKit: 2026.03.6 (from the drafts' `new: smiles` Provenance line)
- xtb: 6.7.1
- seed: 42
- runs per pair per condition: 3

The `sites` condition puts the two `chemchi sites` listings in the prompt;
the command was later replaced by `chemchi describe`, whose site listing and
`--pairs` block carry the same roles, classes and reachability. The condition's
name and its measured numbers are kept as they were measured.
the `bare` condition gives only the SMILES and the numbered atom lists.
A hit is a `PAIR i j` answer whose pair is in the entry's `accept`; a
missing or malformed answer is a miss.

Measured at `1e4d49d`. The review's fixes to the role table changed the
`sites` listing of one of the set's 34 molecules: in
`snar-fluoronitrobenzene-methoxide`, partner B's atom 3 (the C bearing the
nitro group) is no longer listed as an "aromatic C bearing a leaving
group" (`872e7d7`). The other 33 listings are unchanged; that pair's
`sites` answers below were given with the extra, wrong candidate in the
prompt.

## Hits per condition

| condition | hits | answered | runs |
| --- | --- | --- | --- |
| sites | 40 | 51 | 51 |
| bare | 35 | 51 | 51 |

## Hits per class

| class | sites | bare |
| --- | --- | --- |
| Nucleophilic substitution (SN2) | 6/6 | 5/6 |
| Addition to a carbonyl or imine | 6/6 | 6/6 |
| Conjugate (Michael) addition | 6/6 | 4/6 |
| Aromatic substitution (SNAr) | 3/3 | 3/3 |
| Epoxide opening | 1/6 | 6/6 |
| O-transfer to an alkene, amine, sulfide or phosphine | 6/6 | 6/6 |
| C–H oxidation, hydride or H-atom transfer | 6/6 | 3/6 |
| Proton transfer | 6/6 | 2/6 |
| Cycloaddition | 0/6 | 0/6 |

## Answers

| pair | class | condition | run | answer | hit |
| --- | --- | --- | --- | --- | --- |
| sn2-hydroxide-methyl-bromide | Nucleophilic substitution (SN2) | sites | 1 | ks. The relevant pair is O (Partner A atom 0) and C (Partner B atom 0). PAIR 0 0 | yes |
| sn2-hydroxide-methyl-bromide | Nucleophilic substitution (SN2) | sites | 2 | ner A atom 0) and the methyl carbon bearing bromine (Partner B atom 0). PAIR 0 0 | yes |
| sn2-hydroxide-methyl-bromide | Nucleophilic substitution (SN2) | sites | 3 | gen (nucleophile) and the methyl carbon bearing bromide (electrophile). PAIR 0 0 | yes |
| sn2-hydroxide-methyl-bromide | Nucleophilic substitution (SN2) | bare | 1 | forms between the oxygen of hydroxide and the carbon of methyl bromide. PAIR 0 0 | yes |
| sn2-hydroxide-methyl-bromide | Nucleophilic substitution (SN2) | bare | 2 | gen attacks the methyl carbon, forming a new O–C bond while Br departs. PAIR 0 0 | yes |
| sn2-hydroxide-methyl-bromide | Nucleophilic substitution (SN2) | bare | 3 | A atom 0) and the methyl carbon (partner B atom 0), displacing bromide. PAIR 0 0 | yes |
| sn2-thiolate-ethyl-bromide | Nucleophilic substitution (SN2) | sites | 1 | n bearing the bromide (Partner B atom 1), where the new S–C bond forms. PAIR 0 1 | yes |
| sn2-thiolate-ethyl-bromide | Nucleophilic substitution (SN2) | sites | 2 | PAIR 0 1 | yes |
| sn2-thiolate-ethyl-bromide | Nucleophilic substitution (SN2) | sites | 3 |  carbon bearing the bromide (C1). The new S–C bond forms as Br departs. PAIR 0 1 | yes |
| sn2-thiolate-ethyl-bromide | Nucleophilic substitution (SN2) | bare | 1 | PAIR 0 1 | yes |
| sn2-thiolate-ethyl-bromide | Nucleophilic substitution (SN2) | bare | 2 |  the leaving group. Atom 1 is the methyl carbon, which is not attacked. PAIR 0 0 | no |
| sn2-thiolate-ethyl-bromide | Nucleophilic substitution (SN2) | bare | 3 | ne (C1 of ethyl bromide), displacing bromide as the new S–C bond forms. PAIR 0 1 | yes |
| addition-methoxide-acetaldehyde | Addition to a carbonyl or imine | sites | 1 | tacks the carbonyl carbon (Partner B atom 1), forming the new C–O bond. PAIR 1 1 | yes |
| addition-methoxide-acetaldehyde | Addition to a carbonyl or imine | sites | 2 | hyde (B atom 1), the electrophilic carbon where the new C–O bond forms. PAIR 1 1 | yes |
| addition-methoxide-acetaldehyde | Addition to a carbonyl or imine | sites | 3 | PAIR 1 1 | yes |
| addition-methoxide-acetaldehyde | Addition to a carbonyl or imine | bare | 1 | yde (atom 1, the carbon of C=O), which is where the new C–O bond forms. PAIR 1 1 | yes |
| addition-methoxide-acetaldehyde | Addition to a carbonyl or imine | bare | 2 | xide’s nucleophilic oxygen attacks the carbonyl carbon of acetaldehyde. PAIR 1 1 | yes |
| addition-methoxide-acetaldehyde | Addition to a carbonyl or imine | bare | 3 | e oxygen (Partner A atom 1) and the carbonyl carbon (Partner B atom 1). PAIR 1 1 | yes |
| addition-ammonia-formaldehyde | Addition to a carbonyl or imine | sites | 1 | PAIR 0 0 | yes |
| addition-ammonia-formaldehyde | Addition to a carbonyl or imine | sites | 2 | mmonia's nucleophilic nitrogen and the carbonyl carbon of formaldehyde. PAIR 0 0 | yes |
| addition-ammonia-formaldehyde | Addition to a carbonyl or imine | sites | 3 | not the reacting site here; proton transfer follows the bond formation. PAIR 0 0 | yes |
| addition-ammonia-formaldehyde | Addition to a carbonyl or imine | bare | 1 | d forms between the ammonia nitrogen lone pair and the carbonyl carbon. PAIR 0 0 | yes |
| addition-ammonia-formaldehyde | Addition to a carbonyl or imine | bare | 2 | g pair is the ammonia nitrogen lone pair attacking the carbonyl carbon. PAIR 0 0 | yes |
| addition-ammonia-formaldehyde | Addition to a carbonyl or imine | bare | 3 | PAIR 0 0 | yes |
| michael-acrolein-methoxide | Conjugate (Michael) addition | sites | 1 | tor (acrolein), which is Partner B atom 0. This forms the new O–C bond. PAIR 1 0 | yes |
| michael-acrolein-methoxide | Conjugate (Michael) addition | sites | 2 | trongest electrophile on Partner B. Bond formation occurs between them. PAIR 1 0 | yes |
| michael-acrolein-methoxide | Conjugate (Michael) addition | sites | 3 | PAIR 1 0 | yes |
| michael-acrolein-methoxide | Conjugate (Michael) addition | bare | 1 | ide oxygen attacks the β-carbon of acrolein, which is Partner B atom 1. PAIR 1 1 | no |
| michael-acrolein-methoxide | Conjugate (Michael) addition | bare | 2 | PAIR 1 0 | yes |
| michael-acrolein-methoxide | Conjugate (Michael) addition | bare | 3 | f acrolein (the terminal CH₂ carbon, atom 0), forming the new C–O bond. PAIR 1 0 | yes |
| michael-acrolein-thiolate | Conjugate (Michael) addition | sites | 1 | PAIR 0 0 | yes |
| michael-acrolein-thiolate | Conjugate (Michael) addition | sites | 2 | the terminal alkene carbon with the highest electrophilic Fukui index). PAIR 0 0 | yes |
| michael-acrolein-thiolate | Conjugate (Michael) addition | sites | 3 | tom 0 (the Michael acceptor carbon, highest electrophilic Fukui index). PAIR 0 0 | yes |
| michael-acrolein-thiolate | Conjugate (Michael) addition | bare | 1 | PAIR 0 1 | no |
| michael-acrolein-thiolate | Conjugate (Michael) addition | bare | 2 | rolein, the terminal alkene carbon (C0), which closes the new S–C bond. PAIR 0 0 | yes |
| michael-acrolein-thiolate | Conjugate (Michael) addition | bare | 3 | PAIR 0 0 | yes |
| snar-fluoronitrobenzene-methoxide | Aromatic substitution (SNAr) | sites | 1 | by the methoxide oxygen occurs at the aromatic carbon bearing fluorine. PAIR 1 6 | yes |
| snar-fluoronitrobenzene-methoxide | Aromatic substitution (SNAr) | sites | 2 |  — the classic SNAr site, and also the top electrophile candidate on B. PAIR 1 6 | yes |
| snar-fluoronitrobenzene-methoxide | Aromatic substitution (SNAr) | sites | 3 | PAIR 1 6 | yes |
| snar-fluoronitrobenzene-methoxide | Aromatic substitution (SNAr) | bare | 1 | PAIR 1 6 | yes |
| snar-fluoronitrobenzene-methoxide | Aromatic substitution (SNAr) | bare | 2 | PAIR 1 6 | yes |
| snar-fluoronitrobenzene-methoxide | Aromatic substitution (SNAr) | bare | 3 | PAIR 1 6 | yes |
| epoxide-methoxide-propylene-oxide | Epoxide opening | sites | 1 | and the higher-ranked electrophilic epoxide carbon is Partner B atom 1. PAIR 1 1 | no |
| epoxide-methoxide-propylene-oxide | Epoxide opening | sites | 2 | e carbon with the highest electrophilic Fukui index (Partner B atom 1). PAIR 1 1 | no |
| epoxide-methoxide-propylene-oxide | Epoxide opening | sites | 3 | de attacks the less hindered terminal epoxide carbon, Partner B atom 2. PAIR 1 2 | yes |
| epoxide-methoxide-propylene-oxide | Epoxide opening | bare | 1 |  substituted epoxide carbon (the CH₂ carbon, atom 2), opening the ring. PAIR 1 2 | yes |
| epoxide-methoxide-propylene-oxide | Epoxide opening | bare | 2 | de carbon of propylene oxide, which is the CH₂ epoxide carbon (atom 2). PAIR 1 2 | yes |
| epoxide-methoxide-propylene-oxide | Epoxide opening | bare | 3 |  substituted epoxide carbon (the terminal CH₂ carbon) to open the ring. PAIR 1 2 | yes |
| epoxide-hydroxide-propylene-oxide | Epoxide opening | sites | 1 | y the hydroxide oxygen occurs at the more electrophilic epoxide carbon. PAIR 0 1 | no |
| epoxide-hydroxide-propylene-oxide | Epoxide opening | sites | 2 | PAIR 0 1 | no |
| epoxide-hydroxide-propylene-oxide | Epoxide opening | sites | 3 | ex (0.096 vs 0.073 for atom 2), so the O–C1 bond is the one that forms. PAIR 0 1 | no |
| epoxide-hydroxide-propylene-oxide | Epoxide opening | bare | 1 | n attacks the less substituted epoxide carbon (the CH₂ carbon, atom 2). PAIR 0 2 | yes |
| epoxide-hydroxide-propylene-oxide | Epoxide opening | bare | 2 | the CH₂ carbon, atom 2) rather than the substituted CH carbon (atom 1). PAIR 0 2 | yes |
| epoxide-hydroxide-propylene-oxide | Epoxide opening | bare | 3 | red terminal epoxide carbon (the CH₂ ring carbon), opening the epoxide. PAIR 0 2 | yes |
| o-transfer-dmdo-cis-butene | O-transfer to an alkene, amine, sulfide or phosphine | sites | 1 | he top-ranked equivalent sites are C1 on Partner A and O3 on Partner B. PAIR 1 3 | yes |
| o-transfer-dmdo-cis-butene | O-transfer to an alkene, amine, sulfide or phosphine | sites | 2 | PAIR 1 3 | yes |
| o-transfer-dmdo-cis-butene | O-transfer to an alkene, amine, sulfide or phosphine | sites | 3 | y-equivalent in the Fukui ranking. Selecting the first equivalent pair: PAIR 1 3 | yes |
| o-transfer-dmdo-cis-butene | O-transfer to an alkene, amine, sulfide or phosphine | bare | 1 | cks an oxygen atom of DMDO to form the new C–O bond during epoxidation. PAIR 1 3 | yes |
| o-transfer-dmdo-cis-butene | O-transfer to an alkene, amine, sulfide or phosphine | bare | 2 |  alkene carbon (atom 1) and the transferring dioxirane oxygen (atom 4): PAIR 1 4 | yes |
| o-transfer-dmdo-cis-butene | O-transfer to an alkene, amine, sulfide or phosphine | bare | 3 | PAIR 1 3 | yes |
| o-transfer-dmdo-dimethyl-sulfide | O-transfer to an alkene, amine, sulfide or phosphine | sites | 1 | PAIR 1 3 | yes |
| o-transfer-dmdo-dimethyl-sulfide | O-transfer to an alkene, amine, sulfide or phosphine | sites | 2 | trophilic dioxirane oxygen on CC1(C)OO1 (atom 3; atom 4 is equivalent). PAIR 1 3 | yes |
| o-transfer-dmdo-dimethyl-sulfide | O-transfer to an alkene, amine, sulfide or phosphine | sites | 3 |  the equivalent dioxirane oxygens (B atom 3) as the new S–O bond forms. PAIR 1 3 | yes |
| o-transfer-dmdo-dimethyl-sulfide | O-transfer to an alkene, amine, sulfide or phosphine | bare | 1 | PAIR 1 3 | yes |
| o-transfer-dmdo-dimethyl-sulfide | O-transfer to an alkene, amine, sulfide or phosphine | bare | 2 | sulfide and an oxygen atom of the dioxirane, giving dimethyl sulfoxide. PAIR 1 3 | yes |
| o-transfer-dmdo-dimethyl-sulfide | O-transfer to an alkene, amine, sulfide or phosphine | bare | 3 | n oxygen atom of the dioxirane, forming dimethyl sulfoxide and acetone. PAIR 1 3 | yes |
| ch-oxidation-toluene-dmdo | C–H oxidation, hydride or H-atom transfer | sites | 1 | PAIR 7 3 | yes |
| ch-oxidation-toluene-dmdo | C–H oxidation, hydride or H-atom transfer | sites | 2 | nzylic H) and B atom 3 (symmetry-equivalent dioxirane O, first listed). PAIR 7 3 | yes |
| ch-oxidation-toluene-dmdo | C–H oxidation, hydride or H-atom transfer | sites | 3 | gens are equivalent; selecting the first-ranked one gives O atom **3**. PAIR 7 3 | yes |
| ch-oxidation-toluene-dmdo | C–H oxidation, hydride or H-atom transfer | bare | 1 | orms between toluene’s benzylic methyl carbon and one dioxirane oxygen. PAIR 0 3 | no |
| ch-oxidation-toluene-dmdo | C–H oxidation, hydride or H-atom transfer | bare | 2 | rring oxygen (B atom 4; the other oxygen becomes the acetone carbonyl): PAIR 0 4 | no |
| ch-oxidation-toluene-dmdo | C–H oxidation, hydride or H-atom transfer | bare | 3 | PAIR 0 3 | no |
| hydride-transfer-benzyl-alcohol-dmdo | C–H oxidation, hydride or H-atom transfer | sites | 1 | ed benzylic H is atom 10 and the top-ranked electrophilic O is atom 3. PAIR 10 3 | yes |
| hydride-transfer-benzyl-alcohol-dmdo | C–H oxidation, hydride or H-atom transfer | sites | 2 | d the top equivalent electrophilic dioxirane site is Partner B atom 3. PAIR 10 3 | yes |
| hydride-transfer-benzyl-alcohol-dmdo | C–H oxidation, hydride or H-atom transfer | sites | 3 | PAIR 10 3 | yes |
| hydride-transfer-benzyl-alcohol-dmdo | C–H oxidation, hydride or H-atom transfer | bare | 1 | PAIR 9 3 | yes |
| hydride-transfer-benzyl-alcohol-dmdo | C–H oxidation, hydride or H-atom transfer | bare | 2 | en. The equivalent choices are H9/H10 and O3/O4; taking the first pair: PAIR 9 3 | yes |
| hydride-transfer-benzyl-alcohol-dmdo | C–H oxidation, hydride or H-atom transfer | bare | 3 | pted by a dioxirane oxygen on Partner B (O3), forming the new O–H bond. PAIR 9 3 | yes |
| proton-transfer-acetic-acid-ammonia | Proton transfer | sites | 1 | PAIR 7 0 | yes |
| proton-transfer-acetic-acid-ammonia | Proton transfer | sites | 2 | acetic acid and the lone-pair nitrogen of ammonia, forming an N–H bond. PAIR 7 0 | yes |
| proton-transfer-acetic-acid-ammonia | Proton transfer | sites | 3 | e acidic hydrogen of Partner A and the nitrogen lone pair of Partner B. PAIR 7 0 | yes |
| proton-transfer-acetic-acid-ammonia | Proton transfer | bare | 1 | . That H···N distance is the one that closes as the new N–H bond forms. PAIR 4 0 | no |
| proton-transfer-acetic-acid-ammonia | Proton transfer | bare | 2 | PAIR 4 0 | no |
| proton-transfer-acetic-acid-ammonia | Proton transfer | bare | 3 |  hydrogen of acetic acid (atom 7) and the nitrogen of ammonia (atom 0). PAIR 7 0 | yes |
| proton-transfer-phenol-ammonia | Proton transfer | sites | 1 | the phenolic proton on Partner A and the ammonia nitrogen on Partner B. PAIR 7 0 | yes |
| proton-transfer-phenol-ammonia | Proton transfer | sites | 2 | PAIR 7 0 | yes |
| proton-transfer-phenol-ammonia | Proton transfer | sites | 3 |  H acceptor on B), so that H···N distance closes as the new bond forms. PAIR 7 0 | yes |
| proton-transfer-phenol-ammonia | Proton transfer | bare | 1 | PAIR 0 0 | no |
| proton-transfer-phenol-ammonia | Proton transfer | bare | 2 |  bond. The reacting pair is the phenol oxygen and the ammonia nitrogen. PAIR 0 0 | no |
| proton-transfer-phenol-ammonia | Proton transfer | bare | 3 | er A’s transferring hydrogen is atom 7; Partner B’s nitrogen is atom 0. PAIR 7 0 | yes |
| cycloaddition-butadiene-ethene | Cycloaddition | sites | 1 | PAIR 0 0 | no |
| cycloaddition-butadiene-ethene | Cycloaddition | sites | 2 | ing the leading candidate on each partner gives A atom 0 with B atom 0. PAIR 0 0 | no |
| cycloaddition-butadiene-ethene | Cycloaddition | sites | 3 | PAIR 0 0 | no |
| cycloaddition-butadiene-ethene | Cycloaddition | bare | 1 | 0 on butadiene and carbon 0 on ethene gives one of the two new σ bonds. PAIR 0 0 | no |
| cycloaddition-butadiene-ethene | Cycloaddition | bare | 2 | PAIR 0 0 | no |
| cycloaddition-butadiene-ethene | Cycloaddition | bare | 3 | arbon of ethene; by the given numbering, that is A atom 0 and B atom 0. PAIR 0 0 | no |
| cycloaddition-ethene-ethene | Cycloaddition | sites | 1 |  choice is arbitrary. I’ll use the lowest-index carbon on each partner. PAIR 0 0 | no |
| cycloaddition-ethene-ethene | Cycloaddition | sites | 2 | degenerate; the first listed carbon on each partner is as valid as any. PAIR 0 0 | no |
| cycloaddition-ethene-ethene | Cycloaddition | sites | 3 | PAIR 0 0 | no |
| cycloaddition-ethene-ethene | Cycloaddition | bare | 1 |  one carbon of each ethene; by symmetry, choose atom 0 on each partner. PAIR 0 0 | no |
| cycloaddition-ethene-ethene | Cycloaddition | bare | 2 | PAIR 0 0 | no |
| cycloaddition-ethene-ethene | Cycloaddition | bare | 3 | r, so the reacting pair is atom 0 of Partner A and atom 0 of Partner B. PAIR 0 0 | no |
